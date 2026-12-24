"""Microsoft Entra ID login with a federated credential (projected service account token) instead of a client secret."""

import json
import logging

import jwt
import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import Authenticator

from awx.external_auth.plugins._federated import CLIENT_ASSERTION_TYPE
from awx.main.tests.functional.external_auth.conftest import ENTRA, TENANT
from awx.main.tests.functional.external_auth.test_api import patch, post
from awx.main.tests.functional.external_auth.test_login import failed, ok

pytestmark = pytest.mark.django_db

CLAIMS = dict(tid=TENANT, oid='oid-1', ver='2.0', preferred_username='alice@contoso.com', email='alice@contoso.com', email_verified=None, sub='pairwise-sub')
AUTHORITY = 'https://login.microsoftonline.com'


def service_account_token(n=1):
    """Something that looks like a projected token: a signed JWT. The value is checked for by the tests, never decoded by Belfry."""
    return jwt.encode(
        {'iss': 'https://oidc.example/cluster', 'sub': 'system:serviceaccount:belfry:awx', 'aud': ['api://AzureADTokenExchange'], 'n': n},
        'x' * 32,
        algorithm='HS256',
    )


@pytest.fixture
def token_file(tmp_path, settings):
    path = tmp_path / 'token'
    path.write_text(service_account_token(1))
    settings.ENTRA_FEDERATED_TOKEN_FILE = str(path)
    return path


@pytest.fixture
def federated(make_authenticator, entra_idp, token_file):
    entra_idp.expect_assertion = token_file.read_text()
    return make_authenticator(ENTRA, entra_idp, CREDENTIAL_TYPE='federated', SECRET=None)


@pytest.fixture
def secret_auth(make_authenticator, entra_idp):
    return make_authenticator(ENTRA, entra_idp)


def sent(idp):
    assert len(idp.token_requests) >= 1
    return idp.token_requests[-1]


class TestLogin:
    def test_sends_assertion_and_no_secret(self, client, entra_idp, federated, token_file):
        ok(entra_idp.login(client, federated, **CLAIMS))
        url, kwargs = sent(entra_idp)
        data = kwargs['data']
        assert url == f'{AUTHORITY}/{TENANT}/v2.0/token'
        assert data['client_assertion_type'] == CLIENT_ASSERTION_TYPE == 'urn:ietf:params:oauth:client-assertion-type:jwt-bearer'
        assert data['client_assertion'] == token_file.read_text()
        assert data['client_id'] == 'belfry-client' and data['grant_type'] == 'authorization_code'
        assert 'client_secret' not in data
        assert not kwargs.get('auth') and 'Authorization' not in (kwargs.get('headers') or {})
        assert kwargs['allow_redirects'] is False
        assert User.objects.get(username='alice@contoso.com')

    def test_pkce_state_nonce_and_checks_unchanged(self, client, entra_idp, federated):
        ok(entra_idp.login(client, federated, **CLAIMS))
        request = entra_idp.last_authorization_request
        assert request['code_challenge_method'] == 'S256' and request['code_challenge'] and request['state'] and request['nonce']
        assert sent(entra_idp)[1]['data']['code_verifier']
        client.logout()
        failed(entra_idp.login(client, federated, **{**CLAIMS, 'tid': '99999999-2222-3333-4444-555555555555'}), 'wrong_tenant')
        failed(entra_idp.login(client, federated, token_overrides={'drop_nonce': True}, **CLAIMS), 'invalid_token')
        failed(entra_idp.login(client, federated, state_override='wrong', **CLAIMS), 'invalid_state')

    def test_rotated_token_is_picked_up_without_restart(self, client, entra_idp, federated, token_file):
        ok(entra_idp.login(client, federated, **CLAIMS))
        first = sent(entra_idp)[1]['data']['client_assertion']
        rotated = service_account_token(2)
        token_file.write_text(rotated + '\n')  # Kubernetes writes a new file; trailing newline is stripped
        entra_idp.expect_assertion = rotated
        client.logout()
        ok(entra_idp.login(client, federated, **CLAIMS))
        second = sent(entra_idp)[1]['data']['client_assertion']
        assert first != second == rotated

    def test_provider_rejecting_the_assertion_refuses_the_login(self, client, entra_idp, federated):
        entra_idp.expect_assertion = 'something else'
        failed(entra_idp.login(client, federated, **CLAIMS))
        assert not User.objects.filter(username='alice@contoso.com').exists()

    def test_stored_secret_is_never_sent_in_federated_mode(self, client, entra_idp, federated):
        # a secret left in the database by other means (not through the API) must not be sent either
        raw = Authenticator.objects.get(pk=federated.pk)
        raw.configuration['SECRET'] = 'leftover'
        raw.save()
        ok(entra_idp.login(client, federated, **CLAIMS))
        assert 'client_secret' not in sent(entra_idp)[1]['data']
        assert 'leftover' not in json.dumps(sent(entra_idp)[1], default=str)


class TestTokenFile:
    def refused(self, client, idp, authenticator, caplog, expected_log):
        caplog.set_level(logging.INFO)
        failed(idp.login(client, authenticator, **CLAIMS), 'federated_token_unavailable')
        assert idp.token_requests == []
        assert expected_log in caplog.text
        assert not User.objects.filter(username='alice@contoso.com').exists()

    def test_missing_file(self, client, entra_idp, federated, token_file, caplog):
        token_file.unlink()
        self.refused(client, entra_idp, federated, caplog, 'does not exist')
        assert str(token_file) in caplog.text

    def test_empty_file(self, client, entra_idp, federated, token_file, caplog):
        token_file.write_text('  \n')
        self.refused(client, entra_idp, federated, caplog, 'the file is empty')

    def test_unreadable_file(self, client, entra_idp, federated, token_file, caplog, monkeypatch):
        import os

        real_open = os.open

        def deny(path, *args, **kwargs):
            if str(path) == str(token_file):
                raise PermissionError(13, 'denied')
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr(os, 'open', deny)
        self.refused(client, entra_idp, federated, caplog, 'permission denied')

    def test_directory_instead_of_file(self, client, entra_idp, federated, token_file, caplog, tmp_path):
        token_file.unlink()
        token_file.mkdir()
        self.refused(client, entra_idp, federated, caplog, 'not a regular file')

    def test_oversized_file(self, client, entra_idp, federated, token_file, caplog):
        token_file.write_text('a.' + 'b' * 40000 + '.c')
        self.refused(client, entra_idp, federated, caplog, 'larger than 16384')

    def test_not_a_jwt(self, client, entra_idp, federated, token_file, caplog):
        token_file.write_text('not a token')
        self.refused(client, entra_idp, federated, caplog, 'does not contain a JWT')

    def test_no_path_configured(self, client, entra_idp, federated, settings, caplog):
        settings.ENTRA_FEDERATED_TOKEN_FILE = ''
        self.refused(client, entra_idp, federated, caplog, 'no token file is configured')

    def test_token_never_logged(self, client, entra_idp, federated, token_file, caplog):
        caplog.set_level(logging.DEBUG)
        ok(entra_idp.login(client, federated, **CLAIMS))
        token_file.write_text(service_account_token(3)[:-4] + ' bad')
        client.logout()
        failed(entra_idp.login(client, federated, **CLAIMS), 'federated_token_unavailable')
        assert service_account_token(1) not in caplog.text and service_account_token(3)[:-4] not in caplog.text

    def test_default_path_and_environment(self):
        # defaults.py: AZURE_FEDERATED_TOKEN_FILE if set, else a fixed Belfry path; never taken from the authenticator
        from pathlib import Path

        import awx

        source = (Path(awx.__file__).parent / 'settings' / 'defaults.py').read_text()
        assert "os.environ.get('AZURE_FEDERATED_TOKEN_FILE') or '/var/run/secrets/belfry/entra/token'" in source


class TestDestination:
    @pytest.mark.parametrize(
        'endpoint',
        [
            'https://evil.example.com/token',
            f'https://evil.example.com/{TENANT}/oauth2/v2.0/token',
            f'https://login.microsoftonline.com.evil.example.com/{TENANT}/oauth2/v2.0/token',
            f'https://login.microsoftonline.us/{TENANT}/oauth2/v2.0/token',  # another cloud than configured
            'https://login.microsoftonline.com/99999999-2222-3333-4444-555555555555/oauth2/v2.0/token',  # another tenant
            f'https://user@login.microsoftonline.com/{TENANT}/oauth2/v2.0/token',
        ],
    )
    def test_assertion_is_not_sent_to_another_endpoint(self, client, entra_idp, federated, token_file, endpoint, caplog, settings):
        settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = False
        entra_idp.token_endpoint = endpoint
        failed(entra_idp.login(client, federated, **CLAIMS))
        assert entra_idp.token_requests == []
        assert token_file.read_text() not in caplog.text

    def test_plain_http_token_endpoint_is_refused_already_at_discovery(self, client, entra_idp, federated, settings):
        settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = False
        entra_idp.token_endpoint = f'http://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token'
        assert entra_idp.start(client, federated)['Location'] == '/?auth_failed=provider_misconfigured'
        assert entra_idp.token_requests == []

    def test_real_microsoft_token_endpoint_is_accepted(self, client, entra_idp, federated):
        entra_idp.token_endpoint = f'{AUTHORITY}/{TENANT}/oauth2/v2.0/token'
        ok(entra_idp.login(client, federated, **CLAIMS))
        assert sent(entra_idp)[0] == f'{AUTHORITY}/{TENANT}/oauth2/v2.0/token'

    def test_redirect_from_the_token_endpoint_is_not_followed(self, client, entra_idp, federated):
        entra_idp.token_redirect = True
        failed(entra_idp.login(client, federated, **CLAIMS), 'provider_misconfigured')
        assert len(entra_idp.token_requests) == 1 and entra_idp.token_requests[0][1]['allow_redirects'] is False


class TestSwitching:
    def test_client_secret_mode_unchanged_and_sends_no_assertion(self, client, entra_idp, secret_auth):
        ok(entra_idp.login(client, secret_auth, **CLAIMS))
        data = sent(entra_idp)[1]['data']
        assert data['client_secret'] == 's3cret' and 'client_assertion' not in data and 'client_assertion_type' not in data

    def test_no_silent_fallback_from_secret_to_federated(self, client, entra_idp, secret_auth, token_file):
        # the token file exists and is fine, but this authenticator is a client_secret one without a secret: refused, nothing sent
        raw = Authenticator.objects.get(pk=secret_auth.pk)
        raw.configuration.pop('SECRET')
        raw.save()
        failed(entra_idp.login(client, secret_auth, **CLAIMS), 'provider_misconfigured')
        assert entra_idp.token_requests == []

    def test_no_silent_fallback_from_federated_to_secret(self, client, entra_idp, federated, token_file):
        token_file.unlink()
        raw = Authenticator.objects.get(pk=federated.pk)
        raw.configuration['SECRET'] = 'leftover'
        raw.save()
        failed(entra_idp.login(client, federated, **CLAIMS), 'federated_token_unavailable')
        assert entra_idp.token_requests == []

    def test_switch_back_and_forth_through_the_api(self, client, admin, entra_idp, token_file, make_authenticator):
        entra_idp.expect_assertion = token_file.read_text()
        client.force_login(admin)
        base = {'TENANT_ID': TENANT, 'KEY': 'belfry-client'}
        created = post(client, '/api/v2/authenticators/', {'name': 'e', 'type': ENTRA, 'enabled': True, 'configuration': {**base, 'SECRET': 's3cret'}})
        assert created.status_code == 201, created.content
        pk, slug = created.json()['id'], created.json()['slug']
        assert created.json()['configuration']['CREDENTIAL_TYPE'] == 'client_secret'
        auth = Authenticator.objects.get(pk=pk)

        # to federated: the secret must go (a masked secret kept in the body counts as a secret)
        cfg = client.get(f'/api/v2/authenticators/{pk}/').json()['configuration']
        cfg['CREDENTIAL_TYPE'] = 'federated'
        assert patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg}).status_code == 400
        cfg['SECRET'] = None
        resp = patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg})
        assert resp.status_code == 200, resp.content
        raw = Authenticator.objects.filter(pk=pk).values_list('configuration', flat=True).get()
        assert raw['CREDENTIAL_TYPE'] == 'federated' and 'SECRET' not in raw
        assert 'SECRET' not in resp.json()['configuration']
        client.logout()
        entra_idp.pending_nonce = None
        ok(entra_idp.login(client, auth, **CLAIMS))
        assert 'client_secret' not in sent(entra_idp)[1]['data'] and 'client_assertion' in sent(entra_idp)[1]['data']

        # back to client_secret: a secret is required
        client.force_login(admin)
        cfg = client.get(f'/api/v2/authenticators/{pk}/').json()['configuration']
        cfg['CREDENTIAL_TYPE'] = 'client_secret'
        assert patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg}).status_code == 400
        cfg['SECRET'] = 'new-secret'
        assert patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg}).status_code == 200
        assert Authenticator.objects.get(pk=pk).configuration['SECRET'] == 'new-secret'
        client.logout()
        entra_idp.expect_assertion = None
        ok(entra_idp.login(client, Authenticator.objects.get(pk=pk), **{**CLAIMS, 'oid': 'oid-2'}))
        data = sent(entra_idp)[1]['data']
        assert data['client_secret'] == 'new-secret' and 'client_assertion' not in data
        assert slug == Authenticator.objects.get(pk=pk).slug


class TestApi:
    BASE = {'TENANT_ID': TENANT, 'KEY': 'belfry-client'}

    def create(self, client, admin, **config):
        client.force_login(admin)
        return post(client, '/api/v2/authenticators/', {'name': 'e', 'type': ENTRA, 'enabled': False, 'configuration': {**self.BASE, **config}})

    def test_federated_without_secret_is_created_and_stores_no_secret(self, client, admin):
        resp = self.create(client, admin, CREDENTIAL_TYPE='federated')
        assert resp.status_code == 201, resp.content
        assert 'SECRET' not in resp.json()['configuration']
        raw = Authenticator.objects.filter(pk=resp.json()['id']).values_list('configuration', flat=True).get()
        assert 'SECRET' not in raw

    @pytest.mark.parametrize('secret', [None, ''])
    def test_federated_with_empty_secret_is_fine(self, client, admin, secret):
        resp = self.create(client, admin, CREDENTIAL_TYPE='federated', SECRET=secret)
        assert resp.status_code == 201, resp.content
        assert 'SECRET' not in Authenticator.objects.filter(pk=resp.json()['id']).values_list('configuration', flat=True).get()

    def test_federated_with_secret_is_refused(self, client, admin):
        resp = self.create(client, admin, CREDENTIAL_TYPE='federated', SECRET='abc')
        assert resp.status_code == 400 and 'SECRET' in resp.json() and 'federated' in str(resp.json()['SECRET'])
        assert not Authenticator.objects.exists()

    @pytest.mark.parametrize('extra', [{}, {'SECRET': None}, {'SECRET': ''}, {'CREDENTIAL_TYPE': 'client_secret'}])
    def test_client_secret_needs_a_secret(self, client, admin, extra):
        resp = self.create(client, admin, **extra)
        assert resp.status_code == 400 and 'SECRET' in resp.json(), resp.content
        assert not Authenticator.objects.exists()

    def test_unknown_credential_type(self, client, admin):
        resp = self.create(client, admin, CREDENTIAL_TYPE='certificate', SECRET='x')
        assert resp.status_code == 400 and 'CREDENTIAL_TYPE' in resp.json()

    @pytest.mark.parametrize(
        'name',
        ['TOKEN_FILE', 'FEDERATED_TOKEN_FILE', 'ENTRA_FEDERATED_TOKEN_FILE', 'AZURE_FEDERATED_TOKEN_FILE', 'CLIENT_ASSERTION', 'ADDITIONAL_UNVERIFIED_ARGS'],
    )
    def test_token_file_path_cannot_be_configured(self, client, admin, name):
        resp = self.create(client, admin, CREDENTIAL_TYPE='federated', **{name: '/etc/passwd'})
        assert resp.status_code == 400 and name in resp.json(), resp.content
        assert not Authenticator.objects.exists()
        # also not through an update of an existing authenticator
        ok_resp = self.create(client, admin, CREDENTIAL_TYPE='federated')
        pk = ok_resp.json()['id']
        cfg = {**ok_resp.json()['configuration'], name: '/etc/passwd'}
        assert patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg}).status_code == 400
        assert name not in Authenticator.objects.get(pk=pk).configuration

    def test_schema_has_the_field_but_no_path(self, client, admin):
        client.force_login(admin)
        plugins = client.get('/api/v2/authenticator_plugins/').json()
        entra = next(p for p in plugins['authenticators'] if p['type'] == ENTRA)
        names = {f['name']: f for f in entra['configuration_schema']}
        assert names['CREDENTIAL_TYPE']['default'] == 'client_secret'
        assert names['SECRET']['required'] is False
        assert not [n for n in names if 'FILE' in n or 'PATH' in n or 'ASSERTION' in n]

    def test_api_never_shows_path_or_token(self, client, admin, entra_idp, token_file, federated):
        client.force_login(admin)
        text = ''
        for url in (f'/api/v2/authenticators/{federated.pk}/', '/api/v2/authenticators/', '/api/v2/ui_auth/', '/api/v2/authenticator_plugins/'):
            text += client.get(url).content.decode()
        for url in ('/api/v2/settings/all/', '/api/v2/settings/system/', '/api/v2/activity_stream/'):
            text += client.get(url).content.decode()
        assert str(token_file) not in text and token_file.read_text() not in text
        assert 'secrets/belfry' not in text and 'AZURE_FEDERATED_TOKEN_FILE' not in text
        from awx.main.models import ActivityStream

        assert str(token_file) not in ' '.join(str(x.changes) for x in ActivityStream.objects.all())

    def test_existing_authenticator_without_the_field_keeps_working(self, client, entra_idp, secret_auth):
        raw = Authenticator.objects.get(pk=secret_auth.pk)
        raw.configuration.pop('CREDENTIAL_TYPE', None)
        raw.save()
        ok(entra_idp.login(client, secret_auth, **CLAIMS))
        assert sent(entra_idp)[1]['data']['client_secret'] == 's3cret'
