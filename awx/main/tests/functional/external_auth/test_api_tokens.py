"""API tokens next to external login (ansible_base.authentication): tokens keep working, and the two token settings act on real SSO links."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.test import override_settings
from django.utils.timezone import now

from ansible_base.authentication.models import AuthenticatorUser
from ansible_base.oauth2_provider.models import OAuth2AccessToken

from awx.main.models import User
from awx.main.tests.functional.api.test_api_tokens import api, create_token


@pytest.fixture
def alice(db):
    return User.objects.create(username='alice')


@pytest.fixture
def sso_alice(alice, authenticator):
    """alice has logged in through an external provider (a real link)"""
    AuthenticatorUser.objects.create(user=alice, uid='alice@example.com', provider=authenticator)
    return alice


@pytest.mark.django_db
class TestTokensWithExternalLoginInstalled:
    def test_the_oauth_class_is_in_the_api_authentication_classes(self):
        classes = settings.REST_FRAMEWORK['DEFAULT_AUTHENTICATION_CLASSES']
        assert 'ansible_base.oauth2_provider.authentication.LoggedOAuth2Authentication' in classes
        assert 'ansible_base.authentication.bearer_authentication.BearerAuthentication' not in classes

    def test_valid_token_works_wrong_token_does_not(self, alice):
        plain, _ = create_token(alice)
        assert api(token=plain).get('/api/v2/me/').status_code == 200
        assert api(token='not-a-token').get('/api/v2/me/').status_code == 401
        assert api(token=plain + 'x').get('/api/v2/me/').status_code == 401

    def test_read_token_cannot_write(self, alice):
        plain, _ = create_token(alice, scope='read')
        assert api(token=plain).get('/api/v2/me/').status_code == 200
        assert api(token=plain).post('/api/v2/tokens/', {}).status_code == 403
        assert api(token=plain).patch(f'/api/v2/users/{alice.pk}/', {'first_name': 'x'}).status_code == 403
        assert User.objects.get(pk=alice.pk).first_name == ''

    def test_write_token_can_write(self, alice):
        plain, _ = create_token(alice, scope='write')
        assert api(token=plain).patch(f'/api/v2/users/{alice.pk}/', {'first_name': 'x'}).status_code == 200


@pytest.mark.django_db
class TestExternalUsersAndTokens:
    def test_default_is_off(self):
        assert settings.ALLOW_OAUTH2_FOR_EXTERNAL_USERS is False

    def test_token_of_a_user_with_an_sso_link_is_refused(self, alice, authenticator):
        plain, _ = create_token(alice)  # a local user: fine
        assert api(token=plain).get('/api/v2/me/').status_code == 200
        AuthenticatorUser.objects.create(user=alice, uid='alice@example.com', provider=authenticator)  # now alice also logs in with SSO
        assert api(token=plain).get('/api/v2/me/').status_code == 403

    def test_allowed_when_the_setting_is_on(self, alice, authenticator):
        plain, _ = create_token(alice)
        AuthenticatorUser.objects.create(user=alice, uid='alice@example.com', provider=authenticator)
        with override_settings(ALLOW_OAUTH2_FOR_EXTERNAL_USERS=True):
            assert api(token=plain).get('/api/v2/me/').status_code == 200
        assert api(token=plain).get('/api/v2/me/').status_code == 403

    def test_create_a_token_for_an_sso_user(self, sso_alice):
        assert api(sso_alice).post('/api/v2/tokens/', {}).status_code == 403
        assert not OAuth2AccessToken.objects.exists()
        with override_settings(ALLOW_OAUTH2_FOR_EXTERNAL_USERS=True):
            assert api(sso_alice).post('/api/v2/tokens/', {}).status_code == 201

    def test_a_disabled_authenticator_link_still_counts(self, alice, make_authenticator):
        """The link is the user's, whether or not the provider is enabled right now: switching a provider off must not open tokens up."""
        plain, _ = create_token(alice)
        AuthenticatorUser.objects.create(user=alice, uid='x', provider=make_authenticator(enabled=False))
        assert api(token=plain).get('/api/v2/me/').status_code == 403

    def test_both_settings_are_in_the_settings_api(self, alice):
        admin = User.objects.create(username='root', is_superuser=True)
        data = api(admin).get('/api/v2/settings/authentication/').data
        assert data['ALLOW_OAUTH2_FOR_EXTERNAL_USERS'] is False
        assert data['API_TOKEN_EXPIRE_SECONDS'] == 31536000

    def test_token_lifetime_setting(self, alice):
        with override_settings(API_TOKEN_EXPIRE_SECONDS=3600):
            _, data = create_token(alice)
        expires = OAuth2AccessToken.objects.get(pk=data['id']).expires
        assert timedelta(minutes=59) < expires - now() < timedelta(minutes=61)
