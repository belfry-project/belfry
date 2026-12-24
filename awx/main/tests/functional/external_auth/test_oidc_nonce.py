"""The nonce, the state and the PKCE verifier belong to one login of one browser.

The attack of the advisory for social-auth-core 5.2.0: the attacker holds an authorization code that was issued to a victim
(its ID token carries the nonce of the VICTIM's login). The attacker starts a login of their own, so that their browser has a
valid state, and sends the victim's code to the callback. If the identity provider does not enforce PKCE (the fake one does not),
the only thing left to stop it is the nonce: the token must carry the nonce of THIS browser's login.
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import User
from django.test import Client

from ansible_base.authentication.models import Authenticator, AuthenticatorUser

from awx.main.tests.functional.external_auth.conftest import ENTRA, OIDC, TENANT
from awx.main.tests.functional.external_auth.test_login import failed, logged_in, ok

pytestmark = pytest.mark.django_db


def start(idp, client, authenticator):
    """Start a login in this browser. Returns the parameters of the authorization request."""
    response = idp.start(client, authenticator)
    assert response.status_code == 302, response.content
    return {k: v[0] for k, v in parse_qs(urlsplit(response['Location']).query).items()}


def callback(client, authenticator, code, state):
    return client.get(f'/api/social/complete/{authenticator.slug}/', {'code': code, 'state': state})


class TestStolenCode:
    def attack(self, idp, authenticator, **claims):
        victim, attacker = Client(), Client()
        victim_request = start(idp, victim, authenticator)
        code = idp.prepare(nonce=victim_request['nonce'], sub='victim-sub', preferred_username='victim', **claims)  # issued to the victim
        attacker_request = start(idp, attacker, authenticator)
        return victim, attacker, victim_request, attacker_request, code

    def test_code_of_another_browser_with_the_attackers_own_state_is_refused(self, idp, authenticator):
        _victim, attacker, _vr, attacker_request, code = self.attack(idp, authenticator)
        failed(callback(attacker, authenticator, code, attacker_request['state']), 'invalid_token')
        assert not logged_in(attacker)
        assert not User.objects.exists() and not AuthenticatorUser.objects.exists()

    def test_with_the_state_of_the_victim_too(self, idp, authenticator):
        _victim, attacker, victim_request, _ar, code = self.attack(idp, authenticator)
        failed(callback(attacker, authenticator, code, victim_request['state']))
        assert not logged_in(attacker) and not User.objects.exists()

    def test_the_victim_still_logs_in_with_their_own_code(self, idp, authenticator):
        victim, attacker, victim_request, attacker_request, code = self.attack(idp, authenticator)
        failed(callback(attacker, authenticator, code, attacker_request['state']))
        own_code = idp.prepare(nonce=victim_request['nonce'], sub='victim-sub', preferred_username='victim')  # the attacker used up the first one
        ok(callback(victim, authenticator, own_code, victim_request['state']))
        assert User.objects.get().username == 'victim'

    def test_entra_too(self, entra_idp, make_authenticator):
        entra = make_authenticator(ENTRA, entra_idp)
        claims = dict(tid=TENANT, oid='oid-victim', ver='2.0', email_verified=None)
        victim, attacker = Client(), Client()
        victim_request = start(entra_idp, victim, entra)
        code = entra_idp.prepare(nonce=victim_request['nonce'], sub='pairwise', preferred_username='victim@contoso.com', **claims)
        attacker_request = start(entra_idp, attacker, entra)
        failed(callback(attacker, entra, code, attacker_request['state']), 'invalid_token')
        assert not User.objects.exists()


class TestNormalLogins:
    def test_login_works(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        assert logged_in(client)

    def test_two_tabs_of_one_browser(self, client, idp, authenticator):
        first, second = start(idp, client, authenticator), start(idp, client, authenticator)
        assert first['state'] != second['state'] and first['nonce'] != second['nonce'] and first['code_challenge'] != second['code_challenge']
        code_second = idp.prepare(nonce=second['nonce'])
        code_first = idp.prepare(nonce=first['nonce'])
        ok(callback(client, authenticator, code_second, second['state']))
        ok(callback(client, authenticator, code_first, first['state']))  # the session was rotated by the first login
        assert User.objects.count() == 1 and idp.last_token_request['code_verifier']

    def test_two_tabs_keep_their_own_verifier(self, client, idp, authenticator):
        first, second = start(idp, client, authenticator), start(idp, client, authenticator)
        seen = {}
        for name, request in (('first', first), ('second', second)):
            ok(callback(client, authenticator, idp.prepare(nonce=request['nonce']), request['state']))
            seen[name] = idp.last_token_request['code_verifier']
        import base64
        import hashlib

        for name, request in (('first', first), ('second', second)):
            digest = base64.urlsafe_b64encode(hashlib.sha256(seen[name].encode()).digest()).decode().rstrip('=')
            assert digest == request['code_challenge'], name

    def test_two_authenticators_in_one_browser(self, client, idp, make_authenticator, authenticator):
        other = make_authenticator(OIDC, idp, name='second')
        a, b = start(idp, client, authenticator), start(idp, client, other)
        ok(callback(client, other, idp.prepare(nonce=b['nonce'], sub='same-person'), b['state']))
        ok(callback(client, authenticator, idp.prepare(nonce=a['nonce'], sub='same-person'), a['state']))

    def test_session_rotation_at_login_keeps_the_other_logins(self, client, idp, authenticator):
        first, second = start(idp, client, authenticator), start(idp, client, authenticator)
        ok(callback(client, authenticator, idp.prepare(nonce=first['nonce']), first['state']))
        # no logout in between: the already logged in browser finishes the second login, which still finds its own entry
        ok(callback(client, authenticator, idp.prepare(nonce=second['nonce']), second['state']))

    def test_state_and_nonce_can_only_be_used_once(self, client, idp, authenticator):
        request = start(idp, client, authenticator)
        code = idp.prepare(nonce=request['nonce'])
        ok(callback(client, authenticator, code, request['state']))
        client.logout()
        failed(callback(client, authenticator, idp.prepare(nonce=request['nonce']), request['state']))  # the same state again
        assert not logged_in(client)

    def test_a_failed_login_uses_up_its_state(self, client, idp, authenticator):
        request = start(idp, client, authenticator)
        failed(callback(client, authenticator, idp.prepare(nonce='not-the-nonce'), request['state']), 'invalid_token')
        failed(callback(client, authenticator, idp.prepare(nonce=request['nonce']), request['state']))
        assert not User.objects.exists()

    def test_missing_nonce_and_unknown_state(self, client, idp, authenticator):
        request = start(idp, client, authenticator)
        failed(callback(client, authenticator, idp.prepare(token_overrides={'no_nonce': True}), 'a-state-nobody-started'))
        request = start(idp, client, authenticator)
        failed(callback(client, authenticator, idp.prepare(token_overrides={'no_nonce': True}), request['state']), 'invalid_token')

    def test_logins_expire(self, client, idp, authenticator, monkeypatch):
        import time

        request = start(idp, client, authenticator)
        real = time.time
        monkeypatch.setattr('awx.external_auth.plugins._oidc.time.time', lambda: real() + 601)
        failed(callback(client, authenticator, idp.prepare(nonce=request['nonce']), request['state']))

    def test_the_number_of_open_logins_is_limited(self, client, idp, authenticator):
        requests = [start(idp, client, authenticator) for _ in range(12)]
        failed(callback(client, authenticator, idp.prepare(nonce=requests[0]['nonce']), requests[0]['state']))  # the oldest was dropped
        ok(callback(client, authenticator, idp.prepare(nonce=requests[-1]['nonce']), requests[-1]['state']))


class TestPkceCannotBeSwitchedOff:
    HOSTILE = {
        'USE_PKCE': False,
        'PKCE_CODE_CHALLENGE_METHOD': 'plain',
        'PKCE_CODE_VERIFIER_LENGTH': 1,
        'ADDITIONAL_UNVERIFIED_ARGS': {'USE_PKCE': False, 'PKCE_CODE_CHALLENGE_METHOD': 'plain'},
    }

    def check(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        params = idp.last_authorization_request
        assert params['code_challenge_method'] == 'S256' and len(params['code_challenge']) == 43
        assert len(idp.last_token_request['code_verifier']) >= 43

    def test_stored_configuration_has_no_effect(self, client, idp, make_authenticator):
        self.check(client, idp, make_authenticator(OIDC, idp, **self.HOSTILE))

    def test_settings_have_no_effect(self, client, idp, authenticator, settings):
        settings.SOCIAL_AUTH_USE_PKCE = False
        settings.SOCIAL_AUTH_PKCE_CODE_CHALLENGE_METHOD = 'plain'
        settings.SOCIAL_AUTH_OIDC_USE_PKCE = False
        self.check(client, idp, authenticator)

    @pytest.mark.parametrize('key', ['USE_PKCE', 'PKCE_CODE_CHALLENGE_METHOD', 'PKCE_CODE_VERIFIER_LENGTH', 'STATE_PARAMETER', 'ADDITIONAL_UNVERIFIED_ARGS'])
    def test_the_api_refuses_the_options(self, admin, client, key):
        import json

        client.force_login(admin)
        body = {
            'name': 'x',
            'type': 'awx.external_auth.plugins.oidc',
            'enabled': True,
            'configuration': {'ISSUER': 'https://idp.example.com', 'KEY': 'k', 'SECRET': 's', key: False},
        }
        response = client.post('/api/v2/authenticators/', json.dumps(body), content_type='application/json')
        assert response.status_code == 400 and key in json.dumps(response.json()), response.content
        assert not Authenticator.objects.filter(name='x').exists()


class TestNoLinkByEmail:
    """social-auth-app-django 5.4.1 (account association by email address): this code never uses its storage helpers."""

    def test_pipeline_has_no_step_that_finds_users_by_email_or_creates_them(self):
        from django.conf import settings

        pipeline = ' '.join(settings.SOCIAL_AUTH_PIPELINE)
        for step in ('associate_by_email', 'create_user', 'user_details', 'get_username', 'social_user'):
            assert step not in pipeline.replace('awx.external_auth.pipeline.resolve_user', '')

    def test_the_storage_helpers_are_never_called(self, client, idp, authenticator, rando):
        from unittest import mock

        from social_django.storage import DjangoUserMixin

        rando.email = 'alice@example.com'
        rando.save()
        with (
            mock.patch.object(DjangoUserMixin, 'get_users_by_email', side_effect=AssertionError('lookup by email')),
            mock.patch.object(DjangoUserMixin, 'create_user', side_effect=AssertionError('storage create_user')),
        ):
            ok(idp.login(client, authenticator, email='alice@example.com', email_verified=True))
        assert AuthenticatorUser.objects.get().user.pk != rando.pk

    @pytest.mark.parametrize('login_email', ['alice@example.com', 'ALICE@EXAMPLE.COM', 'Alice@Example.com', ' alice@example.com'])
    @pytest.mark.parametrize('verified', [True, None, False])
    def test_an_existing_account_with_the_same_email_is_not_linked(self, client, idp, authenticator, rando, login_email, verified):
        rando.email = 'alice@example.com'
        rando.set_unusable_password()
        rando.save()
        ok(idp.login(client, authenticator, email=login_email, email_verified=verified, preferred_username='someone-new'))
        link = AuthenticatorUser.objects.get()
        assert link.user.pk != rando.pk and link.user.username == 'someone-new'
        rando.refresh_from_db()
        assert not AuthenticatorUser.objects.filter(user=rando).exists()

    def test_the_same_with_an_administrator(self, client, idp, authenticator, admin):
        ok(idp.login(client, authenticator, email=admin.email.upper() or 'x@example.com', email_verified=True, preferred_username='someone-new'))
        assert AuthenticatorUser.objects.get().user.pk != admin.pk
