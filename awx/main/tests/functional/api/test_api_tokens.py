"""API tokens: create, list, change, revoke, use, scopes, lifetime."""

import urllib.parse
from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils.timezone import now
from django.urls import resolve
from rest_framework.test import APIRequestFactory, force_authenticate

from ansible_base.oauth2_provider.models import OAuth2AccessToken


class Client:
    """Calls the views the way the other API tests do, but lets the authentication classes of the API do their work (a token is a real Bearer header)."""

    def __init__(self, user=None, token=None, raw_authorization=None):
        self.user = user
        self.authorization = raw_authorization or (f'Bearer {token}' if token else None)

    def request(self, verb, url, data=None, render=True, **kwargs):
        parsed = urllib.parse.urlparse(url)
        factory = APIRequestFactory()
        extra = {'HTTP_ACCEPT': 'application/json', **kwargs}
        if self.authorization:
            extra['HTTP_AUTHORIZATION'] = self.authorization
        if verb in ('get', 'head', 'options', 'delete'):
            request = getattr(factory, verb)(url, **extra)
        else:
            request = getattr(factory, verb)(url, data=data, format='json', **extra)
        if self.user is not None:
            force_authenticate(request, user=self.user)
        view, view_args, view_kwargs = resolve(parsed.path)
        response = view(request, *view_args, **view_kwargs)
        if render and hasattr(response, 'render'):
            response.render()
        return response

    def get(self, url, **kw):
        return self.request('get', url, **kw)

    def post(self, url, data=None, **kw):
        return self.request('post', url, data, **kw)

    def patch(self, url, data=None, **kw):
        return self.request('patch', url, data, **kw)

    def put(self, url, data=None, **kw):
        return self.request('put', url, data, **kw)

    def delete(self, url, **kw):
        return self.request('delete', url, **kw)


def api(user=None, token=None, **kwargs):
    return Client(user=user, token=token, **kwargs)


def create_token(user, scope='write', **extra):
    """Create a token through the API, as the given user. Returns the plain token and the response data."""
    response = api(user).post('/api/v2/tokens/', dict(scope=scope, **extra))
    assert response.status_code == 201, response.data
    return response.data['token'], response.data


@pytest.mark.django_db
class TestCreate:
    def test_create_shows_the_token_once(self, alice):
        plain, data = create_token(alice, description='for scripts')
        assert len(plain) >= 30 and plain != '************'
        assert data['scope'] == 'write'
        assert data['description'] == 'for scripts'
        assert data['summary_fields']['user']['username'] == alice.username
        assert data['application'] is None
        # the database only has the hash
        stored = OAuth2AccessToken.objects.get(pk=data['id'])
        assert stored.token != plain
        assert plain not in stored.token
        assert stored.token.startswith('$sha256$')
        # and nothing shows it again
        client = api(alice)
        for url in (f'/api/v2/tokens/{data["id"]}/', '/api/v2/tokens/', f'/api/v2/users/{alice.pk}/tokens/', f'/api/v2/users/{alice.pk}/personal_tokens/'):
            response = client.get(url)
            assert response.status_code == 200
            assert plain not in response.content.decode()
            assert stored.token not in response.content.decode()
        assert client.get(f'/api/v2/tokens/{data["id"]}/').data['token'] == '************'

    def test_expiry_default_one_year_and_setting(self, alice):
        _plain, data = create_token(alice)
        expires = OAuth2AccessToken.objects.get(pk=data['id']).expires
        assert timedelta(days=364) < expires - now() < timedelta(days=366)
        with override_settings(API_TOKEN_EXPIRE_SECONDS=3600):
            _plain, data = create_token(alice)
        assert timedelta(minutes=59) < OAuth2AccessToken.objects.get(pk=data['id']).expires - now() < timedelta(minutes=61)

    def test_expires_is_not_settable(self, alice):
        _plain, data = create_token(alice, expires='2999-01-01T00:00:00Z')
        assert OAuth2AccessToken.objects.get(pk=data['id']).expires < now() + timedelta(days=366)

    @pytest.mark.parametrize('scope', ['', 'admin', 'read write read', 'openid', 'roles', 'read openid'])
    def test_bad_scope(self, alice, scope):
        response = api(alice).post('/api/v2/tokens/', {'scope': scope})
        assert response.status_code == 400
        assert 'scope' in response.data

    def test_default_scope_is_write(self, alice):
        response = api(alice).post('/api/v2/tokens/', {})
        assert response.status_code == 201
        assert response.data['scope'] == 'write'

    def test_applications_are_not_supported(self, alice):
        response = api(alice).post('/api/v2/tokens/', {'application': 1})
        assert response.status_code == 400
        assert 'application' in response.data

    def test_always_for_yourself(self, admin, alice):
        # the user in the body is ignored, the owner is the one who is logged in
        response = api(admin).post('/api/v2/tokens/', {'user': alice.pk})
        assert response.status_code == 201
        assert OAuth2AccessToken.objects.get(pk=response.data['id']).user == admin

    @pytest.mark.parametrize('path', ['tokens', 'personal_tokens'])
    def test_create_via_user_paths(self, alice, bob, admin, path):
        response = api(alice).post(f'/api/v2/users/{alice.pk}/{path}/', {'description': 'cli', 'scope': 'read'})
        assert response.status_code == 201, response.data
        assert response.data['token'] != '************'
        assert OAuth2AccessToken.objects.get(pk=response.data['id']).user == alice
        # not for somebody else, also not for superusers
        assert api(bob).post(f'/api/v2/users/{alice.pk}/{path}/', {}).status_code == 403
        assert api(admin).post(f'/api/v2/users/{alice.pk}/{path}/', {}).status_code == 403
        assert OAuth2AccessToken.objects.filter(user=alice).count() == 1

    def test_anonymous_cannot_create(self):
        assert api().post('/api/v2/tokens/', {}).status_code == 401


@pytest.mark.django_db
class TestVisibility:
    def test_own_tokens_only(self, alice, bob):
        _p, mine = create_token(alice)
        _p, theirs = create_token(bob)
        ids = [t['id'] for t in api(alice).get('/api/v2/tokens/').data['results']]
        assert ids == [mine['id']]
        assert api(alice).get(f'/api/v2/tokens/{theirs["id"]}/').status_code == 403
        assert api(alice).patch(f'/api/v2/tokens/{theirs["id"]}/', {'description': 'x'}).status_code == 403
        assert api(alice).delete(f'/api/v2/tokens/{theirs["id"]}/').status_code == 403
        assert OAuth2AccessToken.objects.filter(pk=theirs['id']).exists()
        # nor the list of somebody else
        assert api(alice).get(f'/api/v2/users/{bob.pk}/tokens/').status_code == 403

    def test_superuser_sees_and_revokes_all(self, admin, alice):
        _p, theirs = create_token(alice)
        client = api(admin)
        assert theirs['id'] in [t['id'] for t in client.get('/api/v2/tokens/').data['results']]
        assert client.get(f'/api/v2/users/{alice.pk}/tokens/').data['count'] == 1
        assert client.patch(f'/api/v2/tokens/{theirs["id"]}/', {'description': 'revoked by admin'}).status_code == 200
        assert client.delete(f'/api/v2/tokens/{theirs["id"]}/').status_code == 204
        assert not OAuth2AccessToken.objects.filter(pk=theirs['id']).exists()

    def test_system_auditor_reads_but_does_not_change(self, system_auditor, alice):
        _p, theirs = create_token(alice)
        client = api(system_auditor)
        assert client.get(f'/api/v2/tokens/{theirs["id"]}/').status_code == 200
        assert client.patch(f'/api/v2/tokens/{theirs["id"]}/', {'description': 'x'}).status_code == 403
        assert client.delete(f'/api/v2/tokens/{theirs["id"]}/').status_code == 403

    def test_change_description_and_scope_only(self, alice):
        _p, data = create_token(alice)
        client = api(alice)
        response = client.patch(f'/api/v2/tokens/{data["id"]}/', {'description': 'new', 'scope': 'read', 'expires': '2999-01-01T00:00:00Z', 'user': 1})
        assert response.status_code == 200, response.data
        stored = OAuth2AccessToken.objects.get(pk=data['id'])
        assert (stored.description, stored.scope, stored.user) == ('new', 'read', alice)
        assert stored.expires < now() + timedelta(days=366)
        assert client.patch(f'/api/v2/tokens/{data["id"]}/', {'scope': 'admin'}).status_code == 400

    def test_revoke(self, alice):
        plain, data = create_token(alice)
        assert api(token=plain).get('/api/v2/me/').status_code == 200
        assert api(alice).delete(f'/api/v2/tokens/{data["id"]}/').status_code == 204
        assert api(token=plain).get('/api/v2/me/').status_code == 401

    def test_user_links(self, alice):
        related = api(alice).get(f'/api/v2/users/{alice.pk}/').data['related']
        assert related['tokens'] == f'/api/v2/users/{alice.pk}/tokens/'
        assert related['personal_tokens'] == f'/api/v2/users/{alice.pk}/personal_tokens/'
        assert api(alice).get('/api/v2/').data['tokens'] == '/api/v2/tokens/'


@pytest.mark.django_db
class TestUsingTokens:
    def test_bearer(self, alice):
        plain, _ = create_token(alice)
        response = api(token=plain).get('/api/v2/me/')
        assert response.status_code == 200
        assert response.data['results'][0]['username'] == alice.username

    def test_wrong_token(self, alice):
        plain, _ = create_token(alice)
        for bad in (plain[:-1] + ('a' if plain[-1] != 'a' else 'b'), plain.upper(), 'x', '$sha256$' + 'a' * 64):
            assert api(token=bad).get('/api/v2/me/').status_code == 401

    def test_the_stored_hash_is_not_a_token(self, alice):
        _plain, data = create_token(alice)
        stored = OAuth2AccessToken.objects.get(pk=data['id']).token
        assert api(token=stored).get('/api/v2/me/').status_code == 401

    def test_expired_token_is_refused(self, alice):
        plain, data = create_token(alice)
        OAuth2AccessToken.objects.filter(pk=data['id']).update(expires=now() - timedelta(seconds=1))
        assert api(token=plain).get('/api/v2/me/').status_code == 401

    def test_last_used_is_recorded(self, alice, django_capture_on_commit_callbacks):
        plain, data = create_token(alice)
        assert OAuth2AccessToken.objects.get(pk=data['id']).last_used is None
        with django_capture_on_commit_callbacks(execute=True):
            api(token=plain).get('/api/v2/me/')
        assert OAuth2AccessToken.objects.get(pk=data['id']).last_used is not None

    def test_inactive_user(self, alice):
        plain, _ = create_token(alice)
        alice.is_active = False
        alice.save()
        assert api(token=plain).get('/api/v2/me/').status_code in (401, 403)

    def test_token_of_deleted_user_is_gone(self, alice):
        _plain, data = create_token(alice)
        alice.delete()
        assert not OAuth2AccessToken.objects.filter(pk=data['id']).exists()

    def test_token_cannot_be_used_in_the_query_string(self, alice):
        plain, _ = create_token(alice)
        assert api().get(f'/api/v2/me/?access_token={plain}').status_code == 401
        assert api().get(f'/api/v2/me/?token={plain}').status_code == 401
