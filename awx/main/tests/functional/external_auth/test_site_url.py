"""The address of Belfry (TOWER_URL_BASE) and the login methods: a wrong address is refused when a login method is made or turned on,
and never gives a server error when somebody tries to log in. The callback URL follows TOWER_URL_BASE unless it was entered by hand."""

import json
import logging
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from ansible_base.authentication.models import Authenticator

from awx.main.tests.functional.external_auth.conftest import ENTRA, OIDC, OKTA, SAML, TENANT
from awx.main.tests.functional.external_auth.support import _Overlay
from awx.main.tests.functional.external_auth.test_login import failed

pytestmark = pytest.mark.django_db

BAD_BASES = ['', 'https://platformhost', 'https://platformhost/', 'http://belfry.example.org', 'https://', 'belfry.example.org', 'ftp://belfry.example.org']
GOOD = 'https://belfry.example.org'
NO_SAML = SimpleNamespace(entity_id='x', sso_url='https://x.example.org/sso', cert='x')  # the oidc bodies do not use it


def post(client, url, data):
    return client.post(url, json.dumps(data), content_type='application/json')


def patch(client, url, data):
    return client.patch(url, json.dumps(data), content_type='application/json')


@pytest.fixture
def base(monkeypatch):
    """Set TOWER_URL_BASE for the code under test. The settings registry itself refuses some of the values tried here (empty, no scheme),
    but such a value can still come from the environment or the database."""

    def set_base(value):
        monkeypatch.setattr('awx.external_auth.plugins._common.settings', _Overlay({'TOWER_URL_BASE': value}))

    return set_base


@pytest.fixture
def api(client, admin):
    client.force_login(admin)
    return client


def bodies(saml_idp):
    oidc = {'ISSUER': 'https://idp.example.com/', 'KEY': 'client', 'SECRET': 's3cret-value'}
    return {
        'oidc': {'name': 'o', 'type': OIDC, 'enabled': True, 'configuration': dict(oidc)},
        'okta': {'name': 'k', 'type': OKTA, 'enabled': True, 'configuration': dict(oidc)},
        'entra': {'name': 'e', 'type': ENTRA, 'enabled': True, 'configuration': {'TENANT_ID': TENANT, 'KEY': 'client', 'SECRET': 's3cret-value'}},
        'entra_federated': {
            'name': 'f',
            'type': ENTRA,
            'enabled': True,
            'configuration': {'TENANT_ID': TENANT, 'KEY': 'client', 'CREDENTIAL_TYPE': 'federated'},
        },
        'saml': {
            'name': 's',
            'type': SAML,
            'enabled': True,
            'configuration': {'IDP_ENTITY_ID': saml_idp.entity_id, 'IDP_SSO_URL': saml_idp.sso_url, 'IDP_CERT': saml_idp.cert},
        },
    }


KINDS = ['oidc', 'okta', 'entra', 'entra_federated', 'saml']


class TestCreateAndEnable:
    @pytest.mark.parametrize('kind', KINDS)
    @pytest.mark.parametrize('bad', BAD_BASES)
    def test_refused_with_a_message_that_names_the_setting(self, api, base, saml_idp, kind, bad):
        base(bad)
        response = post(api, '/api/v2/authenticators/', bodies(saml_idp)[kind])
        assert response.status_code == 400, response.content
        message = json.dumps(response.json())
        assert 'TOWER_URL_BASE' in message and 'Callback URL' in message
        assert response.json()['configuration']['CALLBACK_URL']
        assert not Authenticator.objects.filter(type__startswith='awx.external_auth').exists()

    @pytest.mark.parametrize('kind', KINDS)
    def test_allowed_with_a_valid_address(self, api, base, saml_idp, kind):
        base(GOOD)
        response = post(api, '/api/v2/authenticators/', bodies(saml_idp)[kind])
        assert response.status_code == 201, response.content
        slug = response.json()['slug']
        assert response.json()['configuration']['CALLBACK_URL'] == f'{GOOD}/api/social/complete/{slug}/'

    @pytest.mark.parametrize('kind', KINDS)
    def test_allowed_when_the_callback_url_is_given(self, api, base, saml_idp, kind):
        base('https://platformhost')
        body = bodies(saml_idp)[kind]
        body['configuration']['CALLBACK_URL'] = 'https://sso.example.org/api/social/complete/mine/'
        response = post(api, '/api/v2/authenticators/', body)
        assert response.status_code == 201, response.content
        assert response.json()['configuration']['CALLBACK_URL'] == 'https://sso.example.org/api/social/complete/mine/'
        assert response.json()['configuration']['CALLBACK_URL_AUTOMATIC'] is False

    def test_enabling_is_refused_while_the_address_is_wrong(self, api, base, saml_idp):
        base(GOOD)
        body = bodies(saml_idp)['oidc']
        body['enabled'] = False
        pk = post(api, '/api/v2/authenticators/', body).json()['id']
        base('https://platformhost')
        response = patch(api, f'/api/v2/authenticators/{pk}/', {'enabled': True})
        assert response.status_code == 400 and 'TOWER_URL_BASE' in json.dumps(response.json())
        assert not Authenticator.objects.get(pk=pk).enabled
        base(GOOD)
        assert patch(api, f'/api/v2/authenticators/{pk}/', {'enabled': True}).status_code == 200

    def test_enabling_is_fine_with_an_explicit_callback(self, api, base, saml_idp):
        base(GOOD)
        body = bodies(saml_idp)['oidc']
        body['enabled'] = False
        body['configuration']['CALLBACK_URL'] = 'https://sso.example.org/cb/'
        pk = post(api, '/api/v2/authenticators/', body).json()['id']
        base('')
        assert patch(api, f'/api/v2/authenticators/{pk}/', {'enabled': True}).status_code == 200


class TestFollowsTheAddress:
    def test_callback_follows_a_changed_address(self, client, base, idp, make_authenticator, api):
        base(GOOD)
        slug = post(api, '/api/v2/authenticators/', {**bodies(NO_SAML)['oidc'], 'configuration': {'ISSUER': idp.issuer, 'KEY': 'k', 'SECRET': 's'}}).json()[
            'slug'
        ]
        authenticator = Authenticator.objects.get(slug=slug)
        base('https://new.example.org')
        client.logout()
        response = idp.start(client, authenticator)
        params = {k: v[0] for k, v in parse_qs(urlsplit(response['Location']).query).items()}
        assert params['redirect_uri'] == f'https://new.example.org/api/social/complete/{slug}/'

    def test_an_entered_callback_does_not_follow(self, client, base, idp, api):
        base(GOOD)
        config = {'ISSUER': idp.issuer, 'KEY': 'k', 'SECRET': 's', 'CALLBACK_URL': 'https://sso.example.org/cb/'}
        slug = post(api, '/api/v2/authenticators/', {**bodies(NO_SAML)['oidc'], 'configuration': config}).json()['slug']
        base('https://new.example.org')
        client.logout()
        response = idp.start(client, Authenticator.objects.get(slug=slug))
        params = {k: v[0] for k, v in parse_qs(urlsplit(response['Location']).query).items()}
        assert params['redirect_uri'] == 'https://sso.example.org/cb/'

    def test_a_form_that_sends_the_configuration_back_keeps_it_automatic(self, base, idp, api):
        base(GOOD)
        created = post(api, '/api/v2/authenticators/', {**bodies(NO_SAML)['oidc'], 'configuration': {'ISSUER': idp.issuer, 'KEY': 'k', 'SECRET': 's'}}).json()
        configuration = api.get(f"/api/v2/authenticators/{created['id']}/").json()['configuration']
        configuration.pop('CALLBACK_URL_AUTOMATIC')  # an older form does not know the flag
        assert patch(api, f"/api/v2/authenticators/{created['id']}/", {'configuration': configuration}).status_code == 200
        assert Authenticator.objects.get(pk=created['id']).configuration['CALLBACK_URL_AUTOMATIC'] is True
        base('https://new.example.org')
        assert patch(api, f"/api/v2/authenticators/{created['id']}/", {'configuration': configuration}).status_code == 200
        assert Authenticator.objects.get(pk=created['id']).configuration['CALLBACK_URL'].startswith('https://new.example.org/')

    def test_saml_metadata_follows_the_address(self, client, base, make_saml_authenticator):
        saml = make_saml_authenticator(CALLBACK_URL_AUTOMATIC=True)
        base('https://new.example.org')
        text = client.get(f'/api/v2/authenticators/{saml.pk}/metadata/').content.decode()
        assert f'https://new.example.org/api/social/complete/{saml.slug}/' in text


class TestLoginNeverAnswers500:
    @pytest.mark.parametrize('bad', ['', 'https://platformhost', 'http://belfry.example.org'])
    @pytest.mark.parametrize('kind', ['oidc', 'okta', 'entra', 'entra_federated'])
    def test_oidc_family(self, client, base, idp, make_authenticator, caplog, kind, bad):
        base(GOOD)
        extra = {'CALLBACK_URL_AUTOMATIC': True}
        authenticator = {
            'oidc': lambda: make_authenticator(OIDC, idp, **extra),
            'okta': lambda: make_authenticator(OKTA, idp, **extra),
            'entra': lambda: make_authenticator(ENTRA, idp, **extra),
            'entra_federated': lambda: make_authenticator(ENTRA, idp, CREDENTIAL_TYPE='federated', SECRET=None, **extra),
        }[kind]()
        base(bad)
        with caplog.at_level(logging.INFO):
            failed(client.get(f'/api/social/login/{authenticator.slug}/'), 'site_url_misconfigured')
        assert 'TOWER_URL_BASE' in caplog.text and authenticator.slug in caplog.text and 's3cret' not in caplog.text

    @pytest.mark.parametrize('bad', ['', 'https://platformhost', 'http://belfry.example.org'])
    def test_saml(self, client, base, make_saml_authenticator, caplog, bad):
        saml = make_saml_authenticator(CALLBACK_URL_AUTOMATIC=True)
        base(bad)
        with caplog.at_level(logging.INFO):
            failed(client.get(f'/api/social/login/{saml.slug}/'), 'site_url_misconfigured')
        assert 'TOWER_URL_BASE' in caplog.text and saml.slug in caplog.text

    def test_a_login_method_made_on_the_placeholder_address_before_this_fix(self, client, base, make_saml_authenticator, make_authenticator, idp):
        """rc.1 stored the callback built from the placeholder address, without the flag: it is still treated as automatic."""
        base('https://platformhost')
        saml = make_saml_authenticator(CALLBACK_URL='https://platformhost/api/social/complete/x/', SP_ENTITY_ID='https://platformhost/api/social/complete/x/')
        failed(client.get(f'/api/social/login/{saml.slug}/'), 'site_url_misconfigured')
        base(GOOD)
        response = client.get(f'/api/social/login/{saml.slug}/')
        assert response.status_code == 302 and response['Location'].startswith('https://')  # on its way to the identity provider
        assert 'auth_failed' not in response['Location']

    def test_saml_library_error_is_a_login_problem(self, client, base, make_saml_authenticator, monkeypatch, caplog):
        from onelogin.saml2.errors import OneLogin_Saml2_Error

        saml = make_saml_authenticator()

        def broken(*args, **kwargs):
            raise OneLogin_Saml2_Error('Invalid dict settings: sp_acs_url_invalid', OneLogin_Saml2_Error.SETTINGS_INVALID)

        monkeypatch.setattr('awx.external_auth.plugins.saml.OneLogin_Saml2_Auth', broken)
        with caplog.at_level(logging.INFO):
            failed(client.get(f'/api/social/login/{saml.slug}/'), 'site_url_misconfigured')
        assert 'TOWER_URL_BASE' in caplog.text and saml.slug in caplog.text

    def test_saml_metadata_with_a_wrong_address(self, client, base, make_saml_authenticator):
        saml = make_saml_authenticator(CALLBACK_URL_AUTOMATIC=True)
        base('https://platformhost')
        response = client.get(f'/api/v2/authenticators/{saml.pk}/metadata/')
        assert response.status_code == 409 and b'TOWER_URL_BASE' in response.content

    def test_explicit_callback_works_whatever_the_address_is(self, client, base, idp, make_authenticator):
        authenticator = make_authenticator(OIDC, idp, CALLBACK_URL='https://sso.example.org/cb/', CALLBACK_URL_AUTOMATIC=False)
        base('')
        response = idp.start(client, authenticator)
        assert response.status_code == 302 and 'auth_failed' not in response['Location']
