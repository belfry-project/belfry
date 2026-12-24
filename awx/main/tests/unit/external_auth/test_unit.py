"""Tests that need no provider and (mostly) no database."""

import json

import pytest
import requests
from rest_framework.serializers import ValidationError

from awx.external_auth import errors, linking
from awx.external_auth.middleware import error_code_for, error_url
from awx.external_auth.plugins import entra_id, okta, oidc
from awx.external_auth.plugins._common import callback_url_for, check_https

pytestmark = pytest.mark.django_db


def test_plugin_discovery_only_ours():
    from ansible_base.authentication.authenticator_plugins.utils import get_authenticator_plugins

    assert sorted(get_authenticator_plugins()) == [
        'awx.external_auth.plugins.entra_id',
        'awx.external_auth.plugins.oidc',
        'awx.external_auth.plugins.okta',
        'awx.external_auth.plugins.saml',
    ]


def test_settings_wiring(settings):
    from django.conf import settings as s

    pipeline = list(s.SOCIAL_AUTH_PIPELINE)
    assert 'ansible_base.authentication.utils.authentication.determine_username_from_uid_social' not in pipeline
    assert 'social_core.pipeline.social_auth.social_user' not in pipeline  # would link to the logged in user
    assert 'social_core.pipeline.user.create_user' not in pipeline
    assert s.ANSIBLE_BASE_AUTHENTICATOR_CLASS_PREFIXES == ['awx.external_auth.plugins']
    assert 'awx.external_auth.middleware.ExternalLoginMiddleware' in s.MIDDLEWARE
    assert 'ansible_base.authentication.middleware.SocialExceptionHandlerMiddleware' not in s.MIDDLEWARE
    assert 'awx.main.backends.AWXModelBackend' == s.AUTHENTICATION_BACKENDS[0]
    classes = s.REST_FRAMEWORK['DEFAULT_AUTHENTICATION_CLASSES']
    assert not any(c.startswith('ansible_base.authentication') for c in classes)
    assert s.SOCIAL_AUTH_SESSION_EXPIRATION is False


@pytest.mark.parametrize(
    'raw,expected',
    [
        ('alice', 'alice'),
        ('a b', 'a_b'),
        ('al/ice\\x', 'al_ice_x'),
        ('alice@example.com', 'alice@example.com'),
        (None, ''),
        (5, ''),
        ('  x  ', 'x'),
        ('é', 'é'),
    ],
)
def test_clean_username(raw, expected):
    assert linking.clean_username(raw) == expected


def test_clean_username_is_bounded():
    assert len(linking.clean_username('x' * 500)) == 120


def test_system_username_none_does_not_crash(settings):
    settings.SYSTEM_USERNAME = None
    assert linking.is_system_username('root') is False
    settings.SYSTEM_USERNAME = 'Root'
    assert linking.is_system_username('rOOT') is True


@pytest.mark.parametrize(
    'exc,code',
    [
        (errors.GroupsOverage(), 'groups_overage'),
        (errors.WrongTenant(), 'wrong_tenant'),
        (errors.AccessDenied(), 'access_denied'),
        (requests.ConnectionError('x'), 'provider_unavailable'),
        (json.JSONDecodeError('x', '', 0), 'provider_unavailable'),
        (KeyError('x'), 'login_refused'),
    ],
)
def test_error_codes(exc, code):
    assert error_code_for(exc) == code


def test_error_url_is_local_and_has_no_message():
    assert error_url('wrong_tenant') == '/?auth_failed=wrong_tenant'


def test_callback_url_from_tower_url_base(settings):
    settings.TOWER_URL_BASE = 'https://belfry.example.org/'
    assert callback_url_for('abc') == 'https://belfry.example.org/api/social/complete/abc/'


def test_check_https(settings):
    settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = False
    with pytest.raises(ValidationError):
        check_https('X', 'http://idp.example.com')
    assert check_https('X', 'https://idp.example.com')
    settings.EXTERNAL_AUTH_ALLOW_INSECURE_HTTP = True
    assert check_https('X', 'http://localhost:8080')
    with pytest.raises(ValidationError):
        check_https('X', 'ftp://idp.example.com')


def validate(config_class, **data):
    serializer = config_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def test_oidc_configuration_defaults():
    data = validate(oidc.GenericOIDCConfiguration, ISSUER='https://idp.example.com/', KEY='k', SECRET='s')
    assert data['ISSUER'] == 'https://idp.example.com/'
    assert data['SCOPE'][0] == 'openid' and data['JWT_ALGORITHMS'] == ['RS256'] and data['LINK_EXISTING_USERS'] is False


def test_okta_default_scope_has_groups():
    assert 'groups' in validate(okta.OktaConfiguration, ISSUER='https://x.okta.com', KEY='k', SECRET='s')['SCOPE']


def test_openid_scope_always_requested():
    assert validate(oidc.GenericOIDCConfiguration, ISSUER='https://i.example.com', KEY='k', SECRET='s', SCOPE=['email'])['SCOPE'] == ['openid', 'email']


@pytest.mark.parametrize('tenant', ['common', 'organizations', 'contoso.onmicrosoft.com', '', '1111'])
def test_entra_tenant_must_be_guid(tenant):
    with pytest.raises(ValidationError):
        validate(entra_id.EntraIDConfiguration, TENANT_ID=tenant, KEY='k', SECRET='s')


def test_entra_issuer_per_cloud():
    plugin = entra_id.AuthenticatorPlugin.__new__(entra_id.AuthenticatorPlugin)
    values = {'TENANT_ID': 'AAAAAAAA-2222-3333-4444-555555555555', 'CLOUD': 'us_government'}
    plugin.setting = lambda name, default=None: values.get(name, default)
    assert plugin.issuer() == 'https://login.microsoftonline.us/aaaaaaaa-2222-3333-4444-555555555555/v2.0'


def test_schema_lists_no_passthrough_fields():
    for cls in (oidc.GenericOIDCConfiguration, okta.OktaConfiguration, entra_id.EntraIDConfiguration):
        names = {f['name'] for f in cls().get_configuration_schema()}
        assert 'ADDITIONAL_UNVERIFIED_ARGS' not in names
        assert 'SECRET' in names


def test_security_options_cannot_be_overridden_by_configuration():
    plugin = oidc.AuthenticatorPlugin.__new__(oidc.AuthenticatorPlugin)
    from awx.external_auth.plugins._oidc import OIDCLoginPlugin

    assert OIDCLoginPlugin.JWT_DECODE_OPTIONS['verify_signature'] is True
    assert plugin.setting('JWT_DECODE_OPTIONS') == OIDCLoginPlugin.JWT_DECODE_OPTIONS
    assert plugin.setting('VERIFY_SSL') is None or plugin.setting('VERIFY_SSL') is True
