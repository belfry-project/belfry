import pytest
from cryptography.fernet import InvalidToken
from django.core.management import call_command

from ansible_base.authentication.models import Authenticator, AuthenticatorUser

from awx.external_auth.secrets import _fernet
from awx.main.tests.functional.external_auth.test_login import ok

pytestmark = pytest.mark.django_db


def test_regenerate_secret_key_reencrypts_authenticators(client, idp, authenticator, settings):
    ok(idp.login(client, authenticator))
    old_key = settings.SECRET_KEY
    raw_secret_before = Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()['SECRET']
    raw_extra_before = AuthenticatorUser.objects.values_list('extra_data', flat=True).get()
    assert _fernet(old_key).decrypt_string(raw_secret_before) == 's3cret'

    new_key = call_command('regenerate_secret_key')

    raw_secret = Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()['SECRET']
    raw_extra = AuthenticatorUser.objects.values_list('extra_data', flat=True).get()
    assert raw_secret != raw_secret_before and raw_extra != raw_extra_before
    assert _fernet(new_key).decrypt_string(raw_secret) == 's3cret'
    assert _fernet(new_key).decrypt_string(raw_extra)['iss'] == idp.issuer
    with pytest.raises(InvalidToken):
        _fernet(old_key).decrypt_string(raw_secret)
    # non secret configuration untouched
    config = Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()
    assert config['KEY'] == 'belfry-client' and config['ISSUER'] == idp.issuer


def test_regenerate_with_custom_key(authenticator, monkeypatch):
    monkeypatch.setenv('TOWER_SECRET_KEY', 'my-own-new-key')
    call_command('regenerate_secret_key', use_custom_key=True)
    raw = Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()['SECRET']
    assert _fernet('my-own-new-key').decrypt_string(raw) == 's3cret'


def test_regenerate_without_authenticators(db):
    call_command('regenerate_secret_key')


def test_regenerate_secret_key_reencrypts_the_saml_private_key(make_saml_authenticator, settings):
    from awx.main.tests.functional.external_auth.fake_saml_idp import make_key_and_cert

    key, cert = make_key_and_cert('sp')
    auth = make_saml_authenticator(SP_PUBLIC_CERT=cert, SP_PRIVATE_KEY=key.decode())
    old = settings.SECRET_KEY
    new = call_command('regenerate_secret_key')
    raw = Authenticator.objects.filter(pk=auth.pk).values_list('configuration', flat=True).get()['SP_PRIVATE_KEY']
    assert _fernet(new).decrypt_string(raw) == key.decode()
    with pytest.raises(InvalidToken):
        _fernet(old).decrypt_string(raw)
