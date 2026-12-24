import pytest

from ansible_base.authentication.backend import get_authentication_backends
from ansible_base.authentication.models import Authenticator

from awx.external_auth.plugins._common import callback_url_for
from awx.main.tests.functional.external_auth.fake_idp import FakeIdP
from awx.main.tests.functional.external_auth.support import settings  # noqa: F401

OIDC = 'awx.external_auth.plugins.oidc'
OKTA = 'awx.external_auth.plugins.okta'
ENTRA = 'awx.external_auth.plugins.entra_id'
TENANT = '11111111-2222-3333-4444-555555555555'


@pytest.fixture(autouse=True)
def _no_migration_check(monkeypatch):
    # the test database is created without migrations, so there is no django_migrations table for the middleware to read
    monkeypatch.setattr('awx.main.middleware.is_migrating', lambda: False)


@pytest.fixture(autouse=True)
def _site_url(settings):  # noqa: F811
    # a fresh install has the placeholder https://platformhost, with which no login method can be used (see test_site_url.py)
    settings.TOWER_URL_BASE = 'https://belfry.example.org'


@pytest.fixture(autouse=True)
def _clear_authenticator_cache():
    get_authentication_backends.cache_clear()
    yield
    get_authentication_backends.cache_clear()


@pytest.fixture
def idp():
    provider = FakeIdP()
    with provider.installed():
        yield provider


@pytest.fixture
def entra_idp():
    provider = FakeIdP(issuer=f'https://login.microsoftonline.com/{TENANT}/v2.0')
    with provider.installed():
        yield provider


@pytest.fixture
def make_authenticator(db):
    def make(type_=OIDC, idp=None, name=None, enabled=True, **config):
        base = {'KEY': 'belfry-client', 'SECRET': 's3cret'}
        if type_ == ENTRA:
            base.update(TENANT_ID=TENANT)
        else:
            base.update(ISSUER=(idp.issuer if idp else 'https://idp.example.com'))
        base.update(config)
        slug = f'sso-{type_.rsplit(".", 1)[-1]}-{Authenticator.objects.count() + 1}'
        base.setdefault('CALLBACK_URL', callback_url_for(slug))
        base.setdefault('GROUPS_CLAIM', 'groups')
        return Authenticator.objects.create(name=name or slug, type=type_, enabled=enabled, slug=slug, configuration=base)

    return make


@pytest.fixture
def authenticator(make_authenticator, idp):
    return make_authenticator(OIDC, idp)


SAML = 'awx.external_auth.plugins.saml'
SP_HOST = 'belfry.example.org'
SP_BASE = f'https://{SP_HOST}'


@pytest.fixture
def saml_idp():
    from awx.main.tests.functional.external_auth.fake_saml_idp import FakeSamlIdP

    return FakeSamlIdP()


@pytest.fixture
def sp_settings(settings):  # noqa: F811
    settings.TOWER_URL_BASE = SP_BASE
    settings.ALLOWED_HOSTS = ['*']
    settings.SESSION_COOKIE_SECURE = True
    settings.CSRF_COOKIE_SECURE = True
    return settings


@pytest.fixture
def make_saml_authenticator(db, saml_idp, sp_settings):
    def make(name=None, enabled=True, idp=None, **config):
        idp = idp or saml_idp
        slug = f'sso-saml-{Authenticator.objects.count() + 1}'
        acs = callback_url_for(slug)
        base = {
            'PRESET': 'okta',
            'IDP_ENTITY_ID': idp.entity_id,
            'IDP_SSO_URL': idp.sso_url,
            'IDP_CERT': idp.cert,
            'SP_ENTITY_ID': acs,
            'CALLBACK_URL': acs,
            'GROUPS_CLAIM': 'groups',
            'ATTR_USERNAME': 'username',
            'ATTR_EMAIL': 'email',
            'ATTR_FIRST_NAME': 'firstName',
            'ATTR_LAST_NAME': 'lastName',
        }
        base.update(config)
        return Authenticator.objects.create(name=name or slug, type=SAML, enabled=enabled, slug=slug, configuration=base)

    return make


@pytest.fixture
def saml(make_saml_authenticator):
    return make_saml_authenticator()
