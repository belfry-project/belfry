"""Real round trip against Keycloak as SAML identity provider. Skipped unless BELFRY_KEYCLOAK_URL is set.

Setup: realm `belfry` with users alice (password pw-alice, group belfry-admins) and bob, and the SAML client created by
`setup_saml.py` (client id http://localhost:8013/api/social/metadata/saml-live/, ACS http://localhost:8013/api/social/complete/saml-live/,
assertion signed with RSA-SHA256, persistent NameID, attributes username, email, firstName, lastName, groups). Run with:
    BELFRY_KEYCLOAK_URL=http://localhost:8180 pytest awx/main/tests/functional/external_auth/test_saml_keycloak_live.py
Keycloak is the browser's counterpart here; Belfry is called through the Django test client, so SameSite rules are not exercised
(see test_saml_security.py::TestCrossSitePost for those).
"""

import os
import re
from html import unescape
from urllib.parse import urlsplit

import pytest
import requests
from django.contrib.auth.models import User
from django.test import Client

from ansible_base.authentication.models import Authenticator, AuthenticatorMap, AuthenticatorUser

from awx.main.tests.functional.external_auth.conftest import SAML
from awx.main.tests.functional.external_auth.test_login import ok

KC = os.environ.get('BELFRY_KEYCLOAK_URL')
BASE = 'http://localhost:8013'
SLUG = 'saml-live'

pytestmark = [pytest.mark.django_db, pytest.mark.skipif(not KC, reason='BELFRY_KEYCLOAK_URL not set')]


@pytest.fixture
def auth(settings, db):
    settings.TOWER_URL_BASE = BASE
    settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = True
    settings.ALLOWED_HOSTS = ['*']
    descriptor = requests.get(f'{KC}/realms/belfry/protocol/saml/descriptor', timeout=30).text
    cert = re.search(r'<ds:X509Certificate>([^<]+)</ds:X509Certificate>', descriptor).group(1)
    acs = f'{BASE}/api/social/complete/{SLUG}/'
    authenticator = Authenticator.objects.create(
        name='keycloak-saml',
        type=SAML,
        slug=SLUG,
        enabled=True,
        configuration={
            'PRESET': 'custom',
            'IDP_ENTITY_ID': f'{KC}/realms/belfry',
            'IDP_SSO_URL': f'{KC}/realms/belfry/protocol/saml',
            'IDP_CERT': cert,
            'SP_ENTITY_ID': f'{BASE}/api/social/metadata/{SLUG}/',
            'CALLBACK_URL': acs,
            'GROUPS_CLAIM': 'groups',
            'ATTR_USERNAME': 'username',
            'ATTR_EMAIL': 'email',
            'ATTR_FIRST_NAME': 'firstName',
            'ATTR_LAST_NAME': 'lastName',
        },
    )
    AuthenticatorMap.objects.create(
        name='admins', authenticator=authenticator, map_type='is_superuser', revoke=True, triggers={'groups': {'has_or': ['belfry-admins']}}
    )
    return authenticator


def browser_login(client, auth, username, password):
    start = client.get(f'/api/social/login/{auth.slug}/', HTTP_HOST='localhost:8013')
    assert start.status_code == 302 and '/realms/belfry/protocol/saml' in start['Location'], start['Location']
    kc = requests.Session()
    page = kc.get(start['Location'], timeout=30)
    assert page.status_code == 200
    for cookie in kc.cookies:
        cookie.secure = False
    action = unescape(re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text).group(1))
    back = kc.post(action, data={'username': username, 'password': password}, timeout=30)
    assert back.status_code == 200, back.text[:300]
    if 'SAMLResponse' not in back.text:
        return None
    form = re.search(r'<form[^>]*action="([^"]+)"', back.text)
    fields = {n: unescape(v) for n, v in re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', back.text)}
    assert unescape(form.group(1)) == f'{BASE}/api/social/complete/{auth.slug}/'
    return client.post(urlsplit(unescape(form.group(1))).path, fields, HTTP_HOST='localhost:8013')


def test_login_with_group_map_and_second_login(auth):
    client = Client()
    ok(browser_login(client, auth, 'alice', 'pw-alice'))
    user = AuthenticatorUser.objects.get().user
    assert user.username == 'alice' and user.is_superuser and user.email == 'alice@example.com' and (user.first_name, user.last_name) == ('Alice', 'Test')
    assert client.get('/api/v2/me/').status_code == 200
    uid = AuthenticatorUser.objects.get().uid
    assert uid and '@' not in uid  # Keycloak's persistent NameID, not the email
    other = Client()
    ok(browser_login(other, auth, 'alice', 'pw-alice'))
    assert User.objects.filter(username='alice').count() == 1 and AuthenticatorUser.objects.get().uid == uid


def test_user_without_the_group_is_no_superuser(auth):
    client = Client()
    ok(browser_login(client, auth, 'bob', 'pw-bob'))
    assert not AuthenticatorUser.objects.get().user.is_superuser


def test_wrong_password_never_reaches_belfry(auth):
    assert browser_login(Client(), auth, 'alice', 'wrong') is None
    assert not User.objects.exists()


def test_replayed_keycloak_response_is_refused(auth):
    client = Client()
    start = client.get(f'/api/social/login/{auth.slug}/', HTTP_HOST='localhost:8013')
    kc = requests.Session()
    page = kc.get(start['Location'], timeout=30)
    for cookie in kc.cookies:
        cookie.secure = False
    action = unescape(re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text).group(1))
    back = kc.post(action, data={'username': 'bob', 'password': 'pw-bob'}, timeout=30)
    fields = {n: unescape(v) for n, v in re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', back.text)}
    path = f'/api/social/complete/{auth.slug}/'
    ok(client.post(path, fields, HTTP_HOST='localhost:8013'))
    again = Client()
    assert 'auth_failed=invalid_state' in again.post(path, fields, HTTP_HOST='localhost:8013')['Location']
    assert 'auth_failed' in client.post(path, fields, HTTP_HOST='localhost:8013')['Location']


def test_local_login_does_not_involve_the_identity_provider(auth, admin):
    """Local password login does not involve the identity provider at all."""
    admin.set_password('Local-pw-123!')
    admin.save()
    client = Client()
    client.post('/api/login/', {'username': admin.username, 'password': 'Local-pw-123!'})
    assert client.get('/api/v2/me/').status_code == 200
