"""Management endpoints: who may use them, what they return, what cannot be created."""

import json

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import Authenticator

from awx.main.tests.functional.external_auth.conftest import ENTRA, OIDC, OKTA
from awx.main.tests.functional.external_auth.test_login import failed, ok

pytestmark = pytest.mark.django_db

MANAGEMENT_URLS = ['/api/v2/authenticators/', '/api/v2/authenticator_maps/', '/api/v2/authenticator_plugins/', '/api/v2/trigger_definition/']


def post(client, url, data):
    return client.post(url, json.dumps(data), content_type='application/json')


def patch(client, url, data):
    return client.patch(url, json.dumps(data), content_type='application/json')


def oidc_body(**config):
    body = {'name': 'corp', 'type': OIDC, 'enabled': True, 'configuration': {'ISSUER': 'https://idp.example.com/', 'KEY': 'client', 'SECRET': 'topsecret'}}
    body['configuration'].update(config)
    return body


class TestPermissions:
    @pytest.mark.parametrize('url', MANAGEMENT_URLS)
    def test_anonymous(self, client, url):
        assert client.get(url).status_code in (401, 403)

    @pytest.mark.parametrize('url', MANAGEMENT_URLS)
    def test_ordinary_user_and_auditor_denied(self, client, url, rando, system_auditor, authenticator):
        for who in (rando, system_auditor):
            client.force_login(who)
            assert client.get(url).status_code == 403, url
        client.force_login(rando)
        assert client.post(url, '{}', content_type='application/json').status_code == 403

    def test_detail_and_related_denied(self, client, rando, authenticator):
        client.force_login(rando)
        assert client.get(f'/api/v2/authenticators/{authenticator.pk}/').status_code == 403
        assert client.delete(f'/api/v2/authenticators/{authenticator.pk}/').status_code == 403
        assert patch(client, f'/api/v2/authenticators/{authenticator.pk}/', {'enabled': False}).status_code == 403
        assert client.get(f'/api/v2/authenticators/{authenticator.pk}/authenticator_maps/').status_code == 403
        assert Authenticator.objects.filter(pk=authenticator.pk, enabled=True).exists()

    def test_every_library_view_except_ui_auth_is_restricted(self):
        """Walk the URL tree: no view of ansible_base.authentication may be reachable without the superuser check."""
        from django.urls import get_resolver

        from awx.external_auth.permissions import IsSuperuser

        seen = []

        def walk(patterns):
            for p in patterns:
                if hasattr(p, 'url_patterns'):
                    walk(p.url_patterns)
                    continue
                cb = p.callback
                cls = getattr(cb, 'cls', None) or getattr(cb, 'view_class', None)
                if cls is not None and cls.__module__.startswith('ansible_base.authentication.views') and cls.__name__ != 'UIAuth':
                    seen.append(cls)
                    assert IsSuperuser in list(cls.permission_classes), cls

        walk(get_resolver().url_patterns)
        assert seen

    def test_superuser_can_use_them(self, client, admin, authenticator):
        client.force_login(admin)
        for url in MANAGEMENT_URLS:
            assert client.get(url).status_code == 200, url

    def test_ui_auth_is_public(self, client, authenticator):
        resp = client.get('/api/v2/ui_auth/')
        assert resp.status_code == 200


class TestSecrets:
    def test_secret_never_returned(self, client, admin):
        client.force_login(admin)
        created = post(client, '/api/v2/authenticators/', oidc_body())
        assert created.status_code == 201, created.content
        assert 'topsecret' not in created.content.decode()
        assert created.json()['configuration']['SECRET'] == '$encrypted$'
        pk = created.json()['id']
        for url in (f'/api/v2/authenticators/{pk}/', '/api/v2/authenticators/', '/api/v2/ui_auth/', '/api/v2/authenticator_plugins/'):
            assert 'topsecret' not in client.get(url).content.decode(), url
        # stored encrypted
        raw = Authenticator.objects.filter(pk=pk).values_list('configuration', flat=True).get()
        assert raw['SECRET'].startswith('$encrypted$') and 'topsecret' not in json.dumps(raw)
        assert Authenticator.objects.get(pk=pk).configuration['SECRET'] == 'topsecret'

    def test_update_with_masked_secret_keeps_secret(self, client, admin):
        client.force_login(admin)
        pk = post(client, '/api/v2/authenticators/', oidc_body()).json()['id']
        cfg = client.get(f'/api/v2/authenticators/{pk}/').json()['configuration']
        cfg['KEY'] = 'changed'
        resp = patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg})
        assert resp.status_code == 200, resp.content
        auth = Authenticator.objects.get(pk=pk)
        assert auth.configuration['SECRET'] == 'topsecret' and auth.configuration['KEY'] == 'changed'

    @pytest.mark.parametrize('value', ['$encrypted$abc', '$encrypted$UTF8$AESCBC$AAAA'])
    def test_secret_that_starts_with_encrypted_is_refused(self, client, admin, value):
        client.force_login(admin)
        pk = post(client, '/api/v2/authenticators/', oidc_body()).json()['id']
        cfg = client.get(f'/api/v2/authenticators/{pk}/').json()['configuration']
        cfg['SECRET'] = value
        resp = patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg})
        assert resp.status_code == 400 and 'SECRET' in resp.content.decode() and '$encrypted$' in resp.content.decode()
        resp = post(client, '/api/v2/authenticators/', {**oidc_body(SECRET=value), 'name': 'other'})
        assert resp.status_code == 400, resp.content
        assert 'SECRET' in resp.content.decode()

    def test_secret_not_in_logs_or_activity(self, client, admin, caplog):
        import logging

        caplog.set_level(logging.DEBUG)
        client.force_login(admin)
        post(client, '/api/v2/authenticators/', oidc_body())
        assert 'topsecret' not in caplog.text
        from awx.main.models import ActivityStream

        assert 'topsecret' not in ' '.join(str(x.changes) for x in ActivityStream.objects.all())


class TestCreation:
    def test_callback_url_is_https_from_tower_url_base(self, client, admin, settings):
        settings.TOWER_URL_BASE = 'https://belfry.example.org'
        client.force_login(admin)
        created = post(client, '/api/v2/authenticators/', oidc_body()).json()
        assert created['configuration']['CALLBACK_URL'] == f'https://belfry.example.org/api/social/complete/{created["slug"]}/'
        assert created['sso_login_url'] == f'/api/social/login/{created["slug"]}/'

    def test_only_our_plugin_types(self, client, admin):
        client.force_login(admin)
        plugins = client.get('/api/v2/authenticator_plugins/').json()['authenticators']
        assert sorted(p['type'] for p in plugins) == [ENTRA, OIDC, OKTA, 'awx.external_auth.plugins.saml']
        for t in (
            'ansible_base.authentication.authenticator_plugins.local',
            'ansible_base.authentication.authenticator_plugins.azuread',
            'ansible_base.authentication.authenticator_plugins.saml',  # the library plugin; ours is plugins.saml
        ):
            body = oidc_body()
            body['type'] = t
            assert post(client, '/api/v2/authenticators/', body).status_code == 400

    def test_schema_has_no_raw_passthrough(self, client, admin):
        client.force_login(admin)
        for plugin in client.get('/api/v2/authenticator_plugins/').json()['authenticators']:
            names = {f['name'] for f in plugin['configuration_schema']}
            assert 'ADDITIONAL_UNVERIFIED_ARGS' not in names
            assert {'LINK_EXISTING_USERS', 'CALLBACK_URL'} <= names
            if not plugin['type'].endswith('.saml'):
                assert {'KEY', 'SECRET'} <= names

    def test_unsupported_keys_rejected(self, client, admin):
        client.force_login(admin)
        for key in ('ADDITIONAL_UNVERIFIED_ARGS', 'JWT_DECODE_OPTIONS', 'VERIFY_SSL', 'ID_TOKEN_ISSUER'):
            resp = post(client, '/api/v2/authenticators/', oidc_body(**{key: {'verify_signature': False}}))
            assert resp.status_code == 400, key

    def test_http_issuer_rejected(self, client, admin):
        client.force_login(admin)
        assert post(client, '/api/v2/authenticators/', oidc_body(ISSUER='http://idp.example.com')).status_code == 400

    def test_http_issuer_allowed_for_development(self, client, admin, settings):
        settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = True
        client.force_login(admin)
        assert post(client, '/api/v2/authenticators/', oidc_body(ISSUER='http://localhost:8080/realms/test')).status_code == 201

    def test_symmetric_algorithms_rejected(self, client, admin):
        client.force_login(admin)
        assert post(client, '/api/v2/authenticators/', oidc_body(JWT_ALGORITHMS=['HS256'])).status_code == 400
        assert post(client, '/api/v2/authenticators/', oidc_body(JWT_ALGORITHMS=['none'])).status_code == 400

    def test_issuer_kept_as_entered(self, client, admin):
        client.force_login(admin)
        created = post(client, '/api/v2/authenticators/', oidc_body())
        assert created.json()['configuration']['ISSUER'] == 'https://idp.example.com/'

    def test_maps_api(self, client, admin, authenticator):
        client.force_login(admin)
        resp = post(
            client,
            '/api/v2/authenticator_maps/',
            {'name': 'su', 'authenticator': authenticator.pk, 'map_type': 'is_superuser', 'revoke': True, 'triggers': {'groups': {'has_or': ['admins']}}},
        )
        assert resp.status_code == 201, resp.content
        assert client.get('/api/v2/trigger_definition/').status_code == 200


class TestLastAuthenticator:
    def test_only_authenticator_can_be_disabled_and_deleted(self, client, admin, authenticator):
        client.force_login(admin)
        url = f'/api/v2/authenticators/{authenticator.pk}/'
        cfg = client.get(url).json()['configuration']
        assert patch(client, url, {'enabled': False, 'configuration': cfg}).status_code == 200
        assert client.delete(url).status_code == 204

    def test_protected_when_local_login_is_disabled(self, authenticator, settings, make_authenticator, idp):
        settings.DISABLE_LOCAL_AUTH = True
        assert authenticator.is_last_enabled is True
        make_authenticator(OKTA, idp, name='second')
        assert authenticator.is_last_enabled is False
        settings.DISABLE_LOCAL_AUTH = False
        assert authenticator.is_last_enabled is False


class TestUiAuth:
    def test_no_authenticators_nothing_changes(self, client):
        data = client.get('/api/v2/ui_auth/').json()
        assert data['ssos'] == [] and data['passwords'] == []
        assert data['show_login_form'] is False

    def test_lists_enabled_sso_only(self, client, idp, make_authenticator):
        make_authenticator(OIDC, idp, name='Corp SSO')
        make_authenticator(OKTA, idp, name='Hidden', enabled=False)
        data = client.get('/api/v2/ui_auth/').json()
        assert [s['name'] for s in data['ssos']] == ['Corp SSO']
        assert data['ssos'][0]['login_url'].startswith('/api/social/login/')
        assert data['ssos'][0]['type'] == 'oidc'


class TestDisabled:
    def test_disabled_authenticator_refused(self, client, idp, authenticator):
        Authenticator.objects.filter(pk=authenticator.pk).update(enabled=False)
        resp = idp.start(client, authenticator)
        assert resp.status_code == 404

    def test_disabled_between_start_and_callback(self, client, idp, make_authenticator):
        auth = make_authenticator(OIDC, idp)
        from urllib.parse import parse_qs, urlsplit

        resp = idp.start(client, auth)
        params = {k: v[0] for k, v in parse_qs(urlsplit(resp['Location']).query).items()}
        idp.pending_nonce = params['nonce']
        code = idp.prepare()
        Authenticator.objects.filter(pk=auth.pk).update(enabled=False, modified=__import__('django').utils.timezone.now())
        failed(client.get(f'/api/social/complete/{auth.slug}/', {'code': code, 'state': params['state']}))
        assert not User.objects.exists()

    def test_unknown_slug(self, client):
        assert client.get('/api/social/login/nope/').status_code == 404


class TestLocalLogin:
    def password_user(self, admin):
        admin.set_password('local-pass')
        admin.save()
        return admin

    def test_local_login_unaffected_without_authenticators(self, client, admin):
        self.password_user(admin)
        resp = client.post('/api/login/', {'username': admin.username, 'password': 'local-pass'})
        assert resp.status_code == 302
        assert client.get('/api/v2/me/').status_code == 200
        from django.test import Client

        assert Client().post('/api/login/', {'username': admin.username, 'password': 'wrong'}).status_code == 401

    def test_local_login_with_sso_configured_and_provider_down(self, client, idp, authenticator, admin):
        self.password_user(admin)
        idp.down = True
        resp = client.post('/api/login/', {'username': admin.username, 'password': 'local-pass'})
        assert resp.status_code == 302 and client.get('/api/v2/me/').status_code == 200
        assert idp.calls == []  # a password login never contacts the identity provider

    def test_wrong_password_does_not_touch_authenticators(self, client, idp, authenticator, admin):
        self.password_user(admin)
        assert client.post('/api/login/', {'username': admin.username, 'password': 'nope'}).status_code == 401

    def test_sso_user_cannot_use_password(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        client.logout()
        assert client.post('/api/login/', {'username': 'alice', 'password': ''}).status_code == 401

    def test_basic_auth_api_still_works(self, client, admin):
        import base64

        self.password_user(admin)
        creds = base64.b64encode(f'{admin.username}:local-pass'.encode()).decode()
        assert client.get('/api/v2/me/', HTTP_AUTHORIZATION=f'Basic {creds}').status_code == 200

    def test_provider_down_during_sso_is_a_redirect_not_an_error(self, client, idp, authenticator):
        idp.down = True
        resp = idp.start(client, authenticator)
        failed(resp, 'provider_unavailable')

    def test_provider_down_at_callback(self, client, idp, authenticator):
        from urllib.parse import parse_qs, urlsplit

        resp = idp.start(client, authenticator)
        params = {k: v[0] for k, v in parse_qs(urlsplit(resp['Location']).query).items()}
        idp.down = True
        failed(client.get(f'/api/social/complete/{authenticator.slug}/', {'code': 'x', 'state': params['state']}), 'provider_unavailable')

    def test_disable_local_auth_keeps_sso_sessions(self, client, idp, authenticator, settings):
        settings.DISABLE_LOCAL_AUTH = True
        ok(idp.login(client, authenticator))
        assert client.get('/api/v2/me/').status_code == 200

    def test_disable_local_auth_still_blocks_password_login(self, client, admin, settings):
        self.password_user(admin)
        settings.DISABLE_LOCAL_AUTH = True
        assert client.post('/api/login/', {'username': admin.username, 'password': 'local-pass'}).status_code == 401

    def test_disable_local_auth_logs_out_local_session(self, client, admin, settings):
        self.password_user(admin)
        assert client.post('/api/login/', {'username': admin.username, 'password': 'local-pass'}).status_code == 302
        settings.DISABLE_LOCAL_AUTH = True
        assert client.get('/api/v2/me/').status_code in (401, 403)


class TestRedirects:
    @pytest.mark.parametrize(
        'target', ['https://evil.example.com/x', '//evil.example.com', '///evil.example.com', 'javascript:alert(1)', '/\\evil.example.com']
    )
    def test_next_cannot_leave_the_site(self, client, idp, authenticator, target):
        resp = idp.login(client, authenticator, next_url=target)
        ok(resp)
        assert resp['Location'] == '/' or resp['Location'].startswith('/'), resp['Location']
        assert 'evil.example.com' not in resp['Location'].split('?')[0] or not resp['Location'].startswith(('http', '//'))

    def test_next_to_local_path_kept(self, client, idp, authenticator):
        resp = idp.login(client, authenticator, next_url='/#/templates')
        ok(resp)
        assert resp['Location'].startswith('/')

    def test_next_on_callback_url_is_sanitized(self, client, idp, authenticator):
        from urllib.parse import parse_qs, urlsplit

        resp = idp.start(client, authenticator)
        params = {k: v[0] for k, v in parse_qs(urlsplit(resp['Location']).query).items()}
        idp.pending_nonce = params['nonce']
        code = idp.prepare()
        resp = client.get(f'/api/social/complete/{authenticator.slug}/', {'code': code, 'state': params['state'], 'next': 'https://evil.example.com/'})
        assert 'evil.example.com' not in resp['Location']


class TestSessionLimits:
    def test_sessions_per_user_applies(self, client, idp, authenticator, settings, mocker):
        mocker.patch('awx.main.signals.consumers.emit_channel_notification')
        from django.test import Client

        settings.SESSIONS_PER_USER = 1
        first = Client()
        ok(idp.login(first, authenticator))
        assert first.get('/api/v2/me/').status_code == 200
        # the sessions are ranked by the time they were created: make sure the first one is clearly the older one
        from datetime import timedelta

        from django.utils import timezone

        from awx.main.models import UserSessionMembership

        UserSessionMembership.objects.update(created=timezone.now() - timedelta(minutes=5))
        second = Client()
        ok(idp.login(second, authenticator))
        assert second.get('/api/v2/me/').status_code == 200
        assert first.get('/api/v2/me/').status_code in (401, 403)
