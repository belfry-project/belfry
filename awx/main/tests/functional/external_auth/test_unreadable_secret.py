"""A login method whose secret can not be decrypted must not break the login page, the list or other logins."""

import json

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.backend import get_authentication_backends
from ansible_base.authentication.models import Authenticator

from awx.external_auth.secrets import _fernet
from awx.main.tests.functional.external_auth.conftest import ENTRA, OIDC
from awx.main.tests.functional.external_auth.test_login import failed, logged_in, ok

pytestmark = pytest.mark.django_db


def raw_configuration(authenticator):
    return Authenticator.objects.filter(pk=authenticator.pk).values_list('configuration', flat=True).get()


def make_unreadable(authenticator):
    """The secret was encrypted with another key (database restored without its key)."""
    configuration = dict(raw_configuration(authenticator))
    configuration['SECRET'] = _fernet('a-key-that-is-gone').encrypt_string('s3cret')
    Authenticator.objects.filter(pk=authenticator.pk).update(configuration=configuration)
    get_authentication_backends.cache_clear()
    return configuration['SECRET']


def api(client, method, url, data=None):
    return getattr(client, method)(url, json.dumps(data) if data is not None else None, content_type='application/json')


class TestUnreadableSecret:
    @pytest.fixture
    def broken_and_healthy(self, make_authenticator, idp):
        broken = make_authenticator(OIDC, idp, name='broken')
        healthy = make_authenticator(OIDC, idp, name='healthy')
        make_unreadable(broken)
        return broken, healthy

    def test_login_page_and_list_still_work(self, client, admin, broken_and_healthy):
        assert client.get('/api/v2/ui_auth/').status_code == 200
        client.force_login(admin)
        listed = client.get('/api/v2/authenticators/')
        assert listed.status_code == 200
        assert {row['name'] for row in listed.json()['results']} == {'broken', 'healthy'}
        assert client.get(f'/api/v2/authenticators/{broken_and_healthy[0].pk}/').status_code == 200

    def test_login_through_a_healthy_method_works(self, client, idp, broken_and_healthy):
        ok(idp.login(client, broken_and_healthy[1]))
        assert logged_in(client)

    def test_login_through_the_broken_method_is_refused(self, client, idp, broken_and_healthy):
        failed(idp.start(client, broken_and_healthy[0]), 'provider_misconfigured')  # refused before the user is sent to the provider
        assert not User.objects.exists()
        assert not any(url.endswith('/token') for _method, url in idp.calls)

    def test_entra_without_readable_secret_is_not_treated_as_federated(self, client, entra_idp, make_authenticator):
        entra = make_authenticator(ENTRA, entra_idp)
        make_unreadable(entra)
        failed(entra_idp.start(client, entra), 'provider_misconfigured')
        assert not User.objects.exists()
        assert not any(url.endswith('/token') for _method, url in entra_idp.calls)

    def test_administrator_can_disable_it_and_the_secret_is_kept(self, client, admin, broken_and_healthy):
        broken, _healthy = broken_and_healthy
        before = raw_configuration(broken)['SECRET']
        client.force_login(admin)
        assert api(client, 'patch', f'/api/v2/authenticators/{broken.pk}/', {'enabled': False}).status_code == 200
        assert not Authenticator.objects.get(pk=broken.pk).enabled
        assert raw_configuration(broken)['SECRET'] == before  # not replaced by an empty or other value

    def test_administrator_can_rename_it_without_losing_the_secret(self, client, admin, broken_and_healthy):
        broken, _healthy = broken_and_healthy
        before = raw_configuration(broken)['SECRET']
        client.force_login(admin)
        assert api(client, 'patch', f'/api/v2/authenticators/{broken.pk}/', {'name': 'renamed'}).status_code == 200
        assert raw_configuration(broken)['SECRET'] == before

    def test_administrator_can_delete_it(self, client, admin, broken_and_healthy):
        broken, healthy = broken_and_healthy
        client.force_login(admin)
        assert client.delete(f'/api/v2/authenticators/{broken.pk}/').status_code == 204
        assert list(Authenticator.objects.values_list('pk', flat=True)) == [healthy.pk]

    def test_administrator_can_give_it_a_new_secret(self, client, idp, admin, broken_and_healthy):
        broken, _healthy = broken_and_healthy
        client.force_login(admin)
        configuration = dict(client.get(f'/api/v2/authenticators/{broken.pk}/').json()['configuration'])
        configuration['SECRET'] = 'a-new-secret'
        answer = api(client, 'patch', f'/api/v2/authenticators/{broken.pk}/', {'configuration': configuration})
        assert answer.status_code == 200, answer.content
        assert Authenticator.objects.get(pk=broken.pk).configuration['SECRET'] == 'a-new-secret'
        client.logout()
        ok(idp.login(client, Authenticator.objects.get(pk=broken.pk)))

    def test_an_empty_value_is_never_made_up(self, broken_and_healthy):
        loaded = Authenticator.objects.get(pk=broken_and_healthy[0].pk)
        assert loaded.configuration['SECRET'] and loaded.configuration['SECRET'].startswith('$encrypted$')
        assert loaded.unreadable_secret_fields == ['SECRET']
        assert Authenticator.objects.get(pk=broken_and_healthy[1].pk).unreadable_secret_fields == []


class TestStoredValuesThatAreNoToken:
    """Only a real token that can not be decrypted is unreadable; everything else behaves as it did before."""

    def set_secret(self, authenticator, value):
        configuration = dict(raw_configuration(authenticator))
        configuration['SECRET'] = value
        Authenticator.objects.filter(pk=authenticator.pk).update(configuration=configuration)
        get_authentication_backends.cache_clear()

    def test_plain_text_is_used_as_it_is(self, authenticator):
        self.set_secret(authenticator, 'not-encrypted-at-all')
        loaded = Authenticator.objects.get(pk=authenticator.pk)
        assert loaded.configuration['SECRET'] == 'not-encrypted-at-all'
        assert loaded.unreadable_secret_fields == []

    @pytest.mark.parametrize('value', [None, 12345])
    def test_a_value_that_is_not_a_string_raises_as_before(self, authenticator, value):
        self.set_secret(authenticator, value)
        with pytest.raises(ValueError):
            Authenticator.objects.get(pk=authenticator.pk)

    @pytest.mark.parametrize('value', ['$encrypted$UTF8$AESCBC$bm90IGEgdG9rZW4=', '$encrypted$UTF8$AESCBC$YWJj'])
    def test_something_that_looks_like_a_token_but_is_none_is_unreadable(self, authenticator, value):
        self.set_secret(authenticator, value)
        assert Authenticator.objects.get(pk=authenticator.pk).unreadable_secret_fields == ['SECRET']
