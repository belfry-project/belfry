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


def test_regenerate_secret_key_warns_about_login_methods_without_plugin(make_authenticator, settings):
    from io import StringIO

    good = make_authenticator()
    broken = make_authenticator(name='gone-plugin', enabled=False)
    # saving validates the type, so the plugin is made unavailable afterwards (for example by a removed plugin)
    Authenticator.objects.filter(pk=broken.pk).update(type='awx.external_auth.plugins.does_not_exist', configuration={'SECRET': 'x'})
    out, err = StringIO(), StringIO()
    new = call_command('regenerate_secret_key', stdout=out, stderr=err)

    assert 'gone-plugin' in err.getvalue() and good.name not in err.getvalue()
    # the login method that can be handled is still re-encrypted, the other one is left alone
    raw = Authenticator.objects.filter(pk=good.pk).values_list('configuration', flat=True).get()['SECRET']
    assert _fernet(new).decrypt_string(raw) == 's3cret'
    assert Authenticator.objects.filter(pk=broken.pk).values_list('configuration', flat=True).get() == {'SECRET': 'x'}


def test_regenerate_stops_when_a_login_method_secret_can_not_be_read(authenticator):
    from django.core.management.base import CommandError

    raw = Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()
    # encrypted with another key, as after a restore of a database without its key
    unreadable = _fernet('some-other-key').encrypt_string('x')
    Authenticator.objects.filter(pk=authenticator.pk).update(configuration={**raw, 'SECRET': unreadable})
    with pytest.raises(CommandError) as e:
        call_command('regenerate_secret_key')
    assert f'Authenticator {authenticator.pk}, field SECRET' in str(e.value)
    assert unreadable.split('$')[-1] not in str(e.value)
    # nothing was changed
    assert Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()['SECRET'] == unreadable
