"""Real round trip against a running Keycloak. Skipped unless BELFRY_KEYCLOAK_URL is set.

Setup (realm, client, users, group): see the docstring of `realm` below.  Run with:
    BELFRY_KEYCLOAK_URL=http://localhost:8180 pytest awx/main/tests/functional/external_auth/test_keycloak_live.py
The test for a stopped provider needs BELFRY_KEYCLOAK_STOPPED=1 (and Keycloak stopped); the others then need BELFRY_KEYCLOAK_URL unset.
"""

import os
import re
from html import unescape
from urllib.parse import urlsplit

import pytest
import requests
from django.test import Client

from ansible_base.authentication.models import AuthenticatorMap, AuthenticatorUser

from awx.main.tests.functional.external_auth.conftest import OIDC
from awx.main.tests.functional.external_auth.test_login import ok

KC = os.environ.get('BELFRY_KEYCLOAK_URL')
STOPPED = os.environ.get('BELFRY_KEYCLOAK_STOPPED')
BASE = 'http://localhost:8013'

pytestmark = pytest.mark.django_db


@pytest.fixture
def realm(make_authenticator, settings):
    """Realm `belfry` with confidential client `belfry-test` (secret kc-secret, redirect http://localhost:8013/*, PKCE S256),
    a groups claim mapper, group `belfry-admins`, users alice (member, password pw-alice) and bob (password pw-bob)."""
    settings.TOWER_URL_BASE = BASE
    settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = True
    auth = make_authenticator(OIDC, None, ISSUER=f'{KC or "http://localhost:8180"}/realms/belfry', KEY='belfry-test', SECRET='kc-secret')
    AuthenticatorMap.objects.create(name='admins', authenticator=auth, map_type='is_superuser', revoke=True, triggers={'groups': {'has_or': ['belfry-admins']}})
    return auth


def allow_secure_cookies_over_http(session):
    """Keycloak marks its cookies Secure; browsers send those to localhost over http, python-requests does not."""
    for cookie in session.cookies:
        cookie.secure = False


def browser_login(client, auth, username, password):
    """Act like a browser: follow the redirect to Keycloak, post the login form, return to Belfry with the code."""
    start = client.get(auth.sso_login_url if hasattr(auth, 'sso_login_url') else f'/api/social/login/{auth.slug}/')
    assert start.status_code == 302 and '/realms/belfry/protocol/openid-connect/auth' in start['Location'], start['Location']
    browser = requests.Session()
    page = browser.get(start['Location'], timeout=30)
    assert page.status_code == 200
    allow_secure_cookies_over_http(browser)
    action = unescape(re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text).group(1))
    back = browser.post(action, data={'username': username, 'password': password}, allow_redirects=False, timeout=30)
    assert back.status_code == 302, back.text[:300]
    location = back.headers['Location']
    assert location.startswith(BASE + '/api/social/complete/')
    parts = urlsplit(location)
    return client.get(f'{parts.path}?{parts.query}')


@pytest.mark.skipif(not KC, reason='needs a running Keycloak (BELFRY_KEYCLOAK_URL)')
class TestKeycloak:
    def test_login_creates_user_and_group_gives_superuser(self, realm):
        client = Client()
        ok(browser_login(client, realm, 'alice', 'pw-alice'))
        link = AuthenticatorUser.objects.get(provider=realm)
        assert link.user.username == 'alice' and link.user.email == 'alice@example.com'
        assert link.user.is_superuser and not link.user.has_usable_password()
        assert client.get('/api/v2/me/').json()['results'][0]['username'] == 'alice'

    def test_user_without_group_is_no_superuser_and_second_login_same_user(self, realm):
        first = Client()
        ok(browser_login(first, realm, 'bob', 'pw-bob'))
        user = AuthenticatorUser.objects.get(provider=realm).user
        assert not user.is_superuser
        ok(browser_login(Client(), realm, 'bob', 'pw-bob'))
        assert AuthenticatorUser.objects.filter(provider=realm).count() == 1

    def test_wrong_password_never_returns_to_belfry(self, realm):
        start = Client().get(f'/api/social/login/{realm.slug}/')
        browser = requests.Session()
        page = browser.get(start['Location'], timeout=30)
        allow_secure_cookies_over_http(browser)
        action = unescape(re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text).group(1))
        resp = browser.post(action, data={'username': 'alice', 'password': 'nope'}, allow_redirects=False, timeout=30)
        assert resp.status_code == 200 and 'Invalid username or password' in resp.text

    def test_local_admin_login_works_with_keycloak_configured(self, realm, admin):
        admin.set_password('local-pw')
        admin.save()
        client = Client()
        assert client.post('/api/login/', {'username': admin.username, 'password': 'local-pw'}).status_code == 302
        assert client.get('/api/v2/me/').json()['results'][0]['username'] == admin.username


@pytest.mark.skipif(not STOPPED, reason='needs Keycloak to be stopped (BELFRY_KEYCLOAK_STOPPED=1)')
class TestKeycloakStopped:
    def test_local_admin_login_works_and_sso_fails_cleanly(self, realm, admin):
        admin.set_password('local-pw')
        admin.save()
        client = Client()
        assert client.post('/api/login/', {'username': admin.username, 'password': 'local-pw'}).status_code == 302
        assert client.get('/api/v2/me/').json()['results'][0]['username'] == admin.username
        resp = Client().get(f'/api/social/login/{realm.slug}/')
        assert resp.status_code == 302 and 'auth_failed=provider_unavailable' in resp['Location'], resp['Location']
