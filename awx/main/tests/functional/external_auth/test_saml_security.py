"""SAML response validation with really signed XML (xmlsec), through the real URLs and the middleware, as a browser behaves."""

import base64
import logging
import time

import pytest
from django.contrib.auth.models import User
from lxml import etree

from ansible_base.authentication.models import AuthenticatorUser

from awx.external_auth.models import SamlLoginState, SamlSeenAssertion
from awx.main.tests.functional.external_auth import saml_support as s
from awx.main.tests.functional.external_auth.fake_saml_idp import EMAIL_FORMAT, IDP_SITE, TRANSIENT, NS, q
from awx.main.tests.functional.external_auth.test_login import failed, ok

pytestmark = pytest.mark.django_db


def attempt(saml, idp, **kw):
    browser = s.new_browser()
    response, request, tree = s.login(browser, saml, idp, **kw)
    return browser, response, request


def refused(saml, idp, code='invalid_token', **kw):
    browser, response, request = attempt(saml, idp, **kw)
    failed(response, code)
    assert not logged_in_browser(browser)
    assert not AuthenticatorUser.objects.exists()
    return browser


def logged_in_browser(browser):
    return browser.get('/api/v2/me/').status_code == 200


class TestSignatures:
    @pytest.mark.parametrize('sign', ['assertion', 'response', 'both'])
    def test_signed_login_works(self, saml, saml_idp, sign):
        browser, response, _ = attempt(saml, saml_idp, sign=sign)
        ok(response)
        assert logged_in_browser(browser)

    def test_unsigned_response_is_refused(self, saml, saml_idp, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.saml'):
            refused(saml, saml_idp, sign='none')
        assert 'No Signature found' in caplog.text or 'no signature' in caplog.text

    def test_requiring_a_signature_cannot_be_switched_off(self, make_saml_authenticator, saml_idp):
        # unknown or hostile settings in the stored configuration have no effect: the checks are not read from it
        auth = make_saml_authenticator(
            WANT_ASSERTIONS_SIGNED=False, SECURITY_CONFIG={'wantAssertionsSigned': False, 'strict': False}, ADDITIONAL_UNVERIFIED_ARGS={'strict': False}
        )
        refused(auth, saml_idp, sign='none')

    @pytest.mark.parametrize('sign', ['assertion', 'response'])
    def test_signature_by_the_wrong_key_is_refused(self, saml, saml_idp, sign):
        refused(saml, saml_idp, sign=sign, key=saml_idp.other_key, cert=saml_idp.other_cert)

    @pytest.mark.parametrize('sign', ['assertion', 'response', 'both'])
    def test_sha1_is_refused(self, saml, saml_idp, sign, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.saml'):
            refused(saml, saml_idp, sign=sign, sha='sha1')
        assert 'eprecated' in caplog.text

    def test_sha512_is_fine(self, saml, saml_idp):
        ok(attempt(saml, saml_idp, sha='sha512')[1])

    def test_only_one_of_two_signatures_valid_is_refused(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, sign='assertion', attributes=s.ATTRIBUTES)
        saml_idp.sign_element(tree, key=saml_idp.other_key, cert=saml_idp.other_cert)  # response signed by somebody else
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_token')

    def test_tampered_content_is_refused(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.wrap(saml_idp.signed_response(request, attributes=s.ATTRIBUTES), 'tampered_after_signing')
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_token')
        assert not User.objects.filter(username__in=['admin']).exists()


class TestCertificateRollover:
    def test_two_certificates_either_signs(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(IDP_CERT_2=saml_idp.next_cert)
        ok(attempt(auth, saml_idp, key=saml_idp.key, cert=saml_idp.cert)[1])
        ok(attempt(auth, saml_idp, key=saml_idp.next_key, cert=saml_idp.next_cert, name_id='user-2', attributes={'username': ['bob']})[1])

    def test_a_third_key_is_refused(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(IDP_CERT_2=saml_idp.next_cert)
        refused(auth, saml_idp, key=saml_idp.other_key, cert=saml_idp.other_cert)

    def test_the_next_key_is_refused_with_one_certificate(self, saml, saml_idp):
        refused(saml, saml_idp, key=saml_idp.next_key, cert=saml_idp.next_cert)

    def test_old_certificate_can_be_removed(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(IDP_CERT=saml_idp.next_cert)
        refused(auth, saml_idp)  # signed with the old key


WRAPPINGS = [
    'evil_assertion_first',
    'evil_assertion_last',
    'evil_wraps_signed',
    'signed_in_extensions',
    'signed_in_object',
    'same_id_evil_first',
    'tampered_after_signing',
    'signature_copied_to_evil',
    'response_wrapped',
]


class TestSignatureWrapping:
    """Each variant keeps a valid signature in the document and puts an unsigned assertion for `admin` where Belfry might read it."""

    @pytest.mark.parametrize('variant', WRAPPINGS)
    @pytest.mark.parametrize('sign', ['assertion', 'response'])
    def test_wrapped_response_is_refused(self, saml, saml_idp, variant, sign):
        if sign == 'response' and variant in ('signed_in_extensions', 'signed_in_object', 'evil_wraps_signed', 'signature_copied_to_evil'):
            pytest.skip('these variants move the assertion signature')
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        genuine = saml_idp.signed_response(request, sign=sign, subject='victim-1', attributes={'username': ['victim'], 'email': ['victim@example.com']})
        wrapped = saml_idp.wrap(genuine, variant)
        response = s.post_response(browser, request, saml_idp, wrapped)
        failed(response, 'invalid_token')
        assert not User.objects.filter(username__in=['admin', 'victim']).exists()
        assert not AuthenticatorUser.objects.exists()
        assert not logged_in_browser(browser)

    def test_comment_in_name_id_does_not_truncate_it(self, make_saml_authenticator, saml_idp):
        """CVE-2017-11427 and friends: `admin@x.com<!---->.evil.com` must not become `admin@x.com`."""
        auth = make_saml_authenticator(UID_ATTRIBUTE=None)
        browser = s.new_browser()
        _, request = s.start(browser, auth, saml_idp)
        xml = saml_idp.response_xml(request, subject='admin@x.com#COMMENT#.evil.com', attributes=s.ATTRIBUTES)
        xml = xml.replace('#COMMENT#', '<!---->')
        tree = etree.fromstring(xml.encode())
        saml_idp.sign_element(q(tree, '/samlp:Response/saml:Assertion')[0])
        s.post_response(browser, request, saml_idp, tree)
        uids = list(AuthenticatorUser.objects.values_list('uid', flat=True))
        assert 'admin@x.com' not in uids
        assert uids in ([], ['admin@x.com.evil.com'])


class TestStrictChecks:
    @pytest.mark.parametrize(
        'options',
        [
            {'audience': 'https://some-other-service.example.com/'},
            {'audience': ''},  # no AudienceRestriction at all
            {'audience_restrictions': [['https://belfry.example.org/'], ['https://other.example.com/']]},
            {'recipient': 'https://belfry.example.org/api/social/complete/other/'},
            {'recipient': ''},
            {'destination': 'https://belfry.example.org/api/social/complete/other/'},
            {'issuer': 'https://evil-idp.example.com/'},
            {'assertion_issuer': 'https://evil-idp.example.com/'},
            {'in_response_to': 'ONELOGIN_somebody_elses_request'},
            {'assertion_in_response_to': 'ONELOGIN_somebody_elses_request'},
            {'in_response_to': None, 'assertion_in_response_to': None},  # as an identity provider initiated response
            {'not_on_or_after': -120, 'scd_not_on_or_after': -120},
            {'scd_not_on_or_after': -120},
            {'not_on_or_after': -120},
            {'not_before': 120},
            {'not_on_or_after': None},
            {'scd_not_on_or_after': None},
            {'scd_not_on_or_after': 2 * 24 * 3600, 'not_on_or_after': 2 * 24 * 3600},
            {'status': 'urn:oasis:names:tc:SAML:2.0:status:Requester'},
            {'session_not_on_or_after': -600},
        ],
        ids=lambda o: ','.join(f'{k}={v}' for k, v in o.items())[:60],
    )
    def test_refused(self, saml, saml_idp, options):
        refused(saml, saml_idp, **options)

    def test_destination_is_required(self, saml, saml_idp, monkeypatch):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        # the response element is not signed in this variant, so the attribute can be removed without breaking the signature
        del tree.attrib['Destination']
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_token')

    def test_recipient_is_compared_exactly_not_as_substring(self, saml, saml_idp):
        acs = saml.configuration['CALLBACK_URL']
        refused(saml, saml_idp, recipient=f'https://evil.example.com/?{acs}')

    def test_small_clock_skew_is_tolerated_everywhere(self, saml, saml_idp):
        # Conditions, SubjectConfirmationData and the authentication session all tolerate the configured skew (60 seconds)
        ok(attempt(saml, saml_idp, not_on_or_after=-20, scd_not_on_or_after=-20, session_not_on_or_after=-20)[1])
        ok(attempt(saml, saml_idp, not_before=20, name_id='user-2', attributes={'username': ['bob']})[1])
        ok(attempt(saml, saml_idp, not_on_or_after=-50, scd_not_on_or_after=-50, name_id='user-3', attributes={'username': ['carol']})[1])

    @pytest.mark.parametrize('field', ['not_on_or_after', 'scd_not_on_or_after', 'session_not_on_or_after'])
    def test_beyond_the_skew_is_refused(self, saml, saml_idp, field):
        refused(saml, saml_idp, **{field: -90})

    def test_not_before_beyond_the_skew_is_refused(self, saml, saml_idp):
        refused(saml, saml_idp, not_before=90)

    def test_library_clock_is_only_shifted_during_validation(self, saml, saml_idp):
        import time as time_module

        from onelogin.saml2.utils import OneLogin_Saml2_Utils

        ok(attempt(saml, saml_idp)[1])
        assert abs(OneLogin_Saml2_Utils.now() - int(time_module.time())) <= 1

    def test_skew_is_configurable_and_capped(self, saml, saml_idp, settings):
        settings.EXTERNAL_AUTH_SAML_CLOCK_SKEW = 0
        refused(saml, saml_idp, not_on_or_after=-20, scd_not_on_or_after=-20)
        settings.EXTERNAL_AUTH_SAML_CLOCK_SKEW = 100000
        refused(saml, saml_idp, not_on_or_after=-3600, scd_not_on_or_after=-3600)
        refused(saml, saml_idp, not_on_or_after=-400, scd_not_on_or_after=-400)

    def test_audience_list_with_ours_in_it_is_fine(self, saml, saml_idp):
        acs = saml.configuration['SP_ENTITY_ID']
        ok(attempt(saml, saml_idp, audience_restrictions=[[acs, 'https://other.example.com/']])[1])

    def test_reasons_are_logged_not_shown(self, saml, saml_idp, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.saml'):
            browser, response, _ = attempt(saml, saml_idp, audience='https://other.example.com/')
        assert response['Location'] == '/?auth_failed=invalid_token'
        assert 'audience' in caplog.text.lower()

    def test_status_not_success_cannot_log_in_even_with_valid_assertion(self, saml, saml_idp):
        refused(saml, saml_idp, status='urn:oasis:names:tc:SAML:2.0:status:AuthnFailed')


class TestLoginStateAndReplay:
    def test_same_response_twice_is_refused(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        ok(s.post_response(browser, request, saml_idp, tree))
        again = s.new_browser()
        failed(s.post_response(again, request, saml_idp, tree), 'invalid_state')
        # even the browser that started it cannot repeat it: the login state was used up
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_state')

    def test_assertion_ids_are_recorded_in_the_database(self, saml, saml_idp):
        _, response, _ = attempt(saml, saml_idp)
        ok(response)
        row = SamlSeenAssertion.objects.get()
        assert row.authenticator_slug == saml.slug and row.expires.timestamp() > time.time()

    def test_an_assertion_seen_by_another_process_is_refused(self, saml, saml_idp):
        """The record is in the database, not in memory: a login state created elsewhere for the same request id does not help."""
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        ok(s.post_response(browser, request, saml_idp, tree))
        # another process / pod: the same request id in a new login state with a binding secret the attacker holds
        binding = SamlLoginState.start('attacker-state', saml.slug, request['id'])
        other = s.new_browser()
        other.jar[('belfry_saml_' + saml.slug, request['acs'][len('https://belfry.example.org') :])] = type(
            'C',
            (),
            {
                'name': 'belfry_saml_' + saml.slug,
                'value': binding,
                'path': '/api/social/complete/' + saml.slug + '/',
                'secure': True,
                'samesite': 'none',
                'httponly': True,
                'host': other.host,
            },
        )()
        data = saml_idp.post_data(request, tree)
        data['RelayState'] = 'attacker-state'
        failed(s.post_response(other, request, saml_idp, tree) if False else other.post(s.acs_path(request), data, initiator_site=IDP_SITE), 'invalid_token')
        assert AuthenticatorUser.objects.count() == 1

    def test_expired_assertion_ids_are_pruned(self, saml, saml_idp):
        from datetime import timedelta

        from django.utils import timezone

        SamlSeenAssertion.objects.create(authenticator_slug=saml.slug, assertion_id='old', expires=timezone.now() - timedelta(hours=1))
        assert SamlSeenAssertion.use(saml.slug, 'new', timezone.now() + timedelta(minutes=5))
        assert not SamlSeenAssertion.objects.filter(assertion_id='old').exists()
        assert not SamlSeenAssertion.use(saml.slug, 'new', timezone.now() + timedelta(minutes=5))

    def test_same_assertion_id_is_independent_per_authenticator(self, saml, make_saml_authenticator):
        from datetime import timedelta

        from django.utils import timezone

        other = make_saml_authenticator()
        end = timezone.now() + timedelta(minutes=5)
        assert SamlSeenAssertion.use(saml.slug, 'x', end) and SamlSeenAssertion.use(other.slug, 'x', end)

    def test_unsolicited_response_without_any_login_is_refused(self, saml, saml_idp):
        browser = s.new_browser()
        request = {'id': 'ONELOGIN_unsolicited', 'acs': saml.configuration['CALLBACK_URL'], 'issuer': saml.configuration['SP_ENTITY_ID'], 'relay_state': ''}
        tree = saml_idp.signed_response(request, in_response_to=None, assertion_in_response_to=None, attributes=s.ATTRIBUTES)
        failed(browser.post(s.acs_path(request), {'SAMLResponse': saml_idp.encode(tree)}, initiator_site=IDP_SITE), 'invalid_state')
        request['relay_state'] = 'made-up'
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_state')
        assert not User.objects.filter(username='alice').exists()

    def test_idp_initiated_response_is_refused_even_with_a_started_login(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, in_response_to=None, assertion_in_response_to=None, attributes=s.ATTRIBUTES)
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_token')

    def test_get_on_the_acs_url_is_refused(self, saml, saml_idp):
        browser = s.new_browser()
        failed(browser.get(f'/api/social/complete/{saml.slug}/?SAMLResponse=abc&RelayState=x', initiator_site=IDP_SITE), 'invalid_state')

    def test_login_state_expires(self, saml, saml_idp):
        from datetime import timedelta

        from django.utils import timezone

        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        SamlLoginState.objects.update(created=timezone.now() - timedelta(minutes=11))
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_state')

    def test_state_of_another_authenticator_is_refused(self, saml, make_saml_authenticator, saml_idp):
        other = make_saml_authenticator()
        browser = s.new_browser()
        _, request = s.start(browser, other, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        data = saml_idp.post_data(request, tree)
        cookie = [c for c in browser.jar.values()][0]
        browser.jar[('belfry_saml_' + saml.slug, cookie.path)] = type(cookie)(
            ('belfry_saml_' + saml.slug), cookie.value, f'/api/social/complete/{saml.slug}/', True, 'none', True, browser.host
        )
        failed(browser.post(f'/api/social/complete/{saml.slug}/', data, initiator_site=IDP_SITE), 'invalid_state')


class TestCrossSitePost:
    """The callback is a cross-site POST. The session cookie (SameSite=Lax) is not sent with it; the login must still work, safely."""

    def test_the_binding_cookie_is_sent_and_the_session_cookie_is_not(self, saml, saml_idp):
        browser = s.new_browser()
        # an existing session of somebody else, as a logged in browser would have
        User.objects.create_user('old', password='x')
        assert browser.post('/api/login/', {'username': 'old', 'password': 'x'}).status_code in (200, 302)
        assert 'awx_sessionid' in {c.name for c in browser.jar.values()}
        response, request = s.start(browser, saml, saml_idp)
        cookie = response.cookies[f'belfry_saml_{saml.slug}']
        assert cookie['samesite'] == 'None' and cookie['secure'] and cookie['httponly'] and cookie['path'] == f'/api/social/complete/{saml.slug}/'
        assert cookie['max-age'] == 600
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        result = s.post_response(browser, request, saml_idp, tree)
        ok(result)
        sent = browser.log[-1]
        assert sent[0] == 'POST' and sent[2] == IDP_SITE
        assert f'belfry_saml_{saml.slug}' in sent[3] and 'awx_sessionid' not in sent[3]
        # redirected top-level GET after the cross-site POST: the Lax session cookie set by the callback works
        assert result['Location'] == '/'
        after_redirect = browser.get('/api/v2/me/', initiator_site=IDP_SITE)  # the redirect is a top-level GET started by the other site
        assert after_redirect.status_code == 200 and 'awx_sessionid' in browser.log[-1][3]
        assert 'belfry_saml_' + saml.slug not in {c.name for c in browser.jar.values()}  # binding cookie is removed

    def test_session_cookie_set_by_the_callback_is_lax(self, saml, saml_idp):
        browser, response, _ = attempt(saml, saml_idp)
        morsel = response.cookies['awx_sessionid']
        assert (morsel['samesite'] or 'Lax') == 'Lax' and morsel['secure'] and morsel['httponly']

    def test_without_the_cookie_the_login_is_refused(self, saml, saml_idp):
        """A browser that does not send the cookie (blocked, expired, different browser) cannot finish a login."""
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        browser.jar.clear()
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        failed(s.post_response(browser, request, saml_idp, tree), 'invalid_state')
        assert not User.objects.filter(username='alice').exists()

    def test_cookie_is_only_sent_to_the_acs_path(self, saml, saml_idp):
        browser = s.new_browser()
        s.start(browser, saml, saml_idp)
        assert f'belfry_saml_{saml.slug}' not in browser.cookies_for('/api/v2/me/', 'GET', None)
        assert f'belfry_saml_{saml.slug}' not in browser.cookies_for(f'/api/social/complete/{saml.slug}-2/', 'POST', IDP_SITE)
        assert f'belfry_saml_{saml.slug}' in browser.cookies_for(f'/api/social/complete/{saml.slug}/', 'POST', IDP_SITE)

    def test_login_csrf_response_for_an_attacker_does_not_log_the_victim_in(self, saml, saml_idp):
        attacker, victim = s.new_browser(), s.new_browser()
        _, attacker_request = s.start(attacker, saml, saml_idp)
        attacker_tree = saml_idp.signed_response(attacker_request, subject='attacker-1', attributes={'username': ['mallory']})
        # the victim visits a page of the attacker that posts the attacker's response to Belfry
        failed(s.post_response(victim, attacker_request, saml_idp, attacker_tree), 'invalid_state')
        assert not logged_in_browser(victim)
        # the victim has started a login of their own: its cookie does not fit the attacker's state either
        _, victim_request = s.start(victim, saml, saml_idp)
        failed(s.post_response(victim, attacker_request, saml_idp, attacker_tree), 'invalid_state')
        assert not logged_in_browser(victim) and not User.objects.filter(username='mallory').exists()
        # and the attacker's own login still works: a failed attempt of somebody else does not use it up
        ok(s.post_response(attacker, attacker_request, saml_idp, attacker_tree))
        # the victim's own login is not affected either
        victim_tree = saml_idp.signed_response(victim_request, subject='victim-1', attributes={'username': ['victor']})
        ok(s.post_response(victim, victim_request, saml_idp, victim_tree))
        assert User.objects.get(username='victor') != User.objects.get(username='mallory')

    def test_two_logins_in_two_tabs_of_different_authenticators(self, saml, make_saml_authenticator, saml_idp):
        other = make_saml_authenticator()
        browser = s.new_browser()
        _, first = s.start(browser, saml, saml_idp)
        _, second = s.start(browser, other, saml_idp)
        ok(s.post_response(browser, first, saml_idp, saml_idp.signed_response(first, attributes=s.ATTRIBUTES)))
        browser.get('/api/logout/')
        ok(s.post_response(browser, second, saml_idp, saml_idp.signed_response(second, subject='user-9', attributes={'username': ['carol']})))

    def test_the_acs_view_has_no_csrf_token_requirement_but_binding(self, saml, saml_idp):
        """The POST has no CSRF token (a cross-site POST cannot have one); it is the binding cookie and the state that protect it."""
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        response = client.post(f'/api/social/complete/{saml.slug}/', {'SAMLResponse': 'x', 'RelayState': 'y'}, secure=True, HTTP_HOST='belfry.example.org')
        failed(response, 'invalid_state')  # 302 to the error page, not a 403 from the CSRF middleware


class TestRedirects:
    def test_relay_state_cannot_redirect_elsewhere(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        data = saml_idp.post_data(request, tree)
        for relay in ('https://evil.example.com/', '//evil.example.com', '/jobs/', '', request['relay_state'] + 'x'):
            data['RelayState'] = relay
            result = browser.post(s.acs_path(request), data, initiator_site=IDP_SITE)
            failed(result, 'invalid_state')
            assert 'evil' not in result['Location']

    def test_relay_state_sent_to_the_identity_provider_is_only_a_handle(self, saml, saml_idp):
        browser = s.new_browser()
        response, request = s.start(browser, saml, saml_idp, next_url='/jobs/')
        assert request['relay_state'] not in ('/jobs/', '')
        assert 'jobs' not in request['relay_state'] and 'awx_sessionid' not in response['Location']

    def test_next_is_kept_server_side_and_used(self, saml, saml_idp):
        browser, response, _ = attempt(saml, saml_idp, next_url='/jobs/')
        assert ok(response)['Location'] == '/jobs/'

    @pytest.mark.parametrize(
        'target', ['https://evil.example.com/', '//evil.example.com/', '/\\evil.example.com', 'javascript:alert(1)', 'http://belfry.example.org.evil.com/']
    )
    def test_next_to_another_site_lands_on_the_start_page(self, saml, saml_idp, target):
        browser, response, _ = attempt(saml, saml_idp, next_url=target)
        location = ok(response)['Location']
        assert 'evil' not in location and location.startswith('/')


class TestSignatureContent:
    def post_modified(self, saml, saml_idp, modify, caplog):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        modify(tree)
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.saml'):
            failed(s.post_response(browser, request, saml_idp, tree), 'invalid_token')

    @pytest.mark.parametrize('uri', ['file:///etc/passwd', 'http://127.0.0.1:9/x', 'https://evil.example.com/x.xml', 'cid:x'])
    def test_reference_to_something_outside_the_document_is_refused_before_verification(self, saml, saml_idp, caplog, uri):
        def modify(tree):
            signed_info = q(tree, '//ds:SignedInfo')[0]
            extra = etree.SubElement(signed_info, '{%s}Reference' % NS['ds'], URI=uri)
            etree.SubElement(extra, '{%s}DigestMethod' % NS['ds'], Algorithm='http://www.w3.org/2001/04/xmlenc#sha256')
            etree.SubElement(extra, '{%s}DigestValue' % NS['ds']).text = 'AAAA'

        self.post_modified(saml, saml_idp, modify, caplog)
        assert 'something other than the document itself' in caplog.text

    def test_xslt_transform_is_refused(self, saml, saml_idp, caplog):
        def modify(tree):
            transforms = q(tree, '//ds:Reference/ds:Transforms')[0]
            etree.SubElement(transforms, '{%s}Transform' % NS['ds'], Algorithm='http://www.w3.org/TR/1999/REC-xslt-19991116')

        self.post_modified(saml, saml_idp, modify, caplog)
        assert 'transform that is not allowed' in caplog.text

    def test_retrieval_method_is_refused(self, saml, saml_idp, caplog):
        def modify(tree):
            etree.SubElement(q(tree, '//ds:KeyInfo')[0], '{%s}RetrievalMethod' % NS['ds'], URI='http://127.0.0.1:9/key')

        self.post_modified(saml, saml_idp, modify, caplog)
        assert 'retrieval' in caplog.text


class TestXml:
    def post_raw(self, saml, saml_idp, raw):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        data = {'SAMLResponse': base64.b64encode(raw).decode(), 'RelayState': request['relay_state']}
        return browser, browser.post(s.acs_path(request), data, initiator_site=IDP_SITE)

    def test_external_entity_is_refused_and_not_read(self, saml, saml_idp, caplog):
        xml = (
            b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" ID="_x" Version="2.0">&xxe;</samlp:Response>'
        )
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.saml'):
            _, response = self.post_raw(saml, saml_idp, xml)
        failed(response, 'invalid_token')
        assert 'root:' not in caplog.text and 'DTD' in caplog.text

    def test_entity_expansion_is_refused_quickly(self, saml, saml_idp):
        bomb = (
            b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
            + b''.join(b'<!ENTITY lol%d "%s">' % (i, (b'&lol%d;' % (i - 1) if i > 1 else b'&lol;') * 10) for i in range(1, 10))
            + b']><samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" ID="_x" Version="2.0">&lol9;</samlp:Response>'
        )
        started = time.monotonic()
        _, response = self.post_raw(saml, saml_idp, bomb)
        failed(response, 'invalid_token')
        assert time.monotonic() - started < 5

    def test_external_dtd_is_refused(self, saml, saml_idp):
        xml = b'<?xml version="1.0"?><!DOCTYPE r SYSTEM "http://127.0.0.1:9/evil.dtd"><r/>'
        failed(self.post_raw(saml, saml_idp, xml)[1], 'invalid_token')

    def test_valid_signed_response_with_a_dtd_added_is_refused(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        xml = b'<?xml version="1.0"?><!DOCTYPE samlp:Response [<!ENTITY a "b">]>' + etree.tostring(tree)
        data = {'SAMLResponse': base64.b64encode(xml).decode(), 'RelayState': request['relay_state']}
        failed(browser.post(s.acs_path(request), data, initiator_site=IDP_SITE), 'invalid_token')

    @pytest.mark.parametrize('encoding', ['utf-16', 'utf-32'])
    def test_other_encodings_are_refused(self, saml, saml_idp, encoding):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        xml = etree.tostring(saml_idp.signed_response(request, attributes=s.ATTRIBUTES)).decode().encode(encoding)
        data = {'SAMLResponse': base64.b64encode(xml).decode(), 'RelayState': request['relay_state']}
        failed(browser.post(s.acs_path(request), data, initiator_site=IDP_SITE), 'invalid_token')

    @pytest.mark.parametrize('payload', [b'', b'not xml', b'<a/>', b'\x00\x01\x02', b'<' * 5000, b'x' * (1100 * 1024)])
    def test_garbage_is_a_login_failure_not_a_crash(self, saml, saml_idp, payload):
        _, response = self.post_raw(saml, saml_idp, payload)
        assert response.status_code == 302 and 'auth_failed' in response['Location']

    def test_missing_fields(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        failed(browser.post(s.acs_path(request), {'RelayState': request['relay_state']}, initiator_site=IDP_SITE), 'invalid_token')


class TestIdentity:
    def uid(self):
        return AuthenticatorUser.objects.get().uid

    def test_persistent_name_id_is_the_user_id(self, saml, saml_idp):
        ok(attempt(saml, saml_idp, name_id='stable-id-1')[1])
        assert self.uid() == 'stable-id-1'

    @pytest.mark.parametrize('fmt', [TRANSIENT, EMAIL_FORMAT, 'urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified'])
    def test_other_name_id_formats_are_not_a_user_id(self, saml, saml_idp, fmt, caplog):
        refused(saml, saml_idp, code='provider_misconfigured', name_id_format=fmt)

    def test_email_is_never_the_user_id(self, saml, saml_idp):
        refused(
            saml, saml_idp, code='provider_misconfigured', name_id='alice@example.com', name_id_format=EMAIL_FORMAT, attributes={'email': ['alice@example.com']}
        )

    def test_attribute_is_the_user_id_when_configured(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(UID_ATTRIBUTE='uid')
        ok(attempt(auth, saml_idp, name_id='alice@example.com', name_id_format=EMAIL_FORMAT, attributes={'uid': ['00u1abc'], 'username': ['alice']})[1])
        assert self.uid() == '00u1abc'

    def test_transient_name_id_does_not_matter_with_an_uid_attribute(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(UID_ATTRIBUTE='uid')
        ok(attempt(auth, saml_idp, name_id='_transient-1', name_id_format=TRANSIENT, attributes={'uid': ['00u1abc'], 'username': ['alice']})[1])
        assert self.uid() == '00u1abc'

    @pytest.mark.parametrize('values', [[], ['', ' '], ['a', 'b']])
    def test_missing_or_ambiguous_uid_attribute_is_refused(self, make_saml_authenticator, saml_idp, values):
        auth = make_saml_authenticator(UID_ATTRIBUTE='uid')
        refused(auth, saml_idp, code='provider_misconfigured', attributes={'uid': values, 'username': ['alice']} if values else {'username': ['alice']})
