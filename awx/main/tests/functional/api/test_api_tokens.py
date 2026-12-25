"""API tokens: create, list, change, revoke, use, scopes, lifetime."""

import json
import urllib.parse
import warnings
from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils.timezone import now
from django.urls import resolve
from rest_framework.test import APIRequestFactory, force_authenticate

from ansible_base.oauth2_provider.models import OAuth2AccessToken

from awx.main.models import ActivityStream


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


@pytest.mark.django_db
class TestAuditTrail:
    """Creating, changing and revoking tokens is in the activity stream: who, for which user, scope, expiry. Never the token or its hash."""

    def entries(self):
        from awx.main.models import ActivityStream

        return list(ActivityStream.objects.filter(object1='o_auth2_access_token').order_by('pk'))

    def test_create_change_revoke(self, alice):
        plain, data = create_token(alice, scope='write', description='ci')
        assert api(alice).patch(f'/api/v2/tokens/{data["id"]}/', {'scope': 'read'}).status_code == 200
        assert api(alice).delete(f'/api/v2/tokens/{data["id"]}/').status_code == 204

        assert [e.operation for e in self.entries()] == ['create', 'update', 'delete']
        created, updated, deleted = self.entries()
        assert [e.operation for e in (created, updated, deleted)] == ['create', 'update', 'delete']
        for entry in (created, updated, deleted):
            assert entry.actor_id == alice.pk
            assert list(entry.user.values_list('pk', flat=True)) == [alice.pk]
            body = json.loads(entry.changes)
            assert body['user'] == 'alice' and body['id'] == data['id'] and body['expires']
            assert plain not in entry.changes and '$sha256$' not in entry.changes
        assert json.loads(created.changes)['scope'] == 'write'
        assert json.loads(updated.changes)['changes'] == {'scope': ['write', 'read']}
        assert json.loads(deleted.changes)['scope'] == 'read'

    def test_token_created_with_a_token_says_so(self, alice):
        plain, _data = create_token(alice, scope='write')
        response = api(token=plain).post('/api/v2/tokens/', dict(scope='write'))
        assert response.status_code == 201, response.data
        assert json.loads(self.entries()[-1].changes)['authenticated_with'] == 'token'

    def test_superuser_revoking_shows_who_and_for_whom(self, alice, admin):
        _plain, data = create_token(alice)
        assert api(admin).delete(f'/api/v2/tokens/{data["id"]}/').status_code == 204
        entry = self.entries()[-1]
        assert entry.actor_id == admin.pk and json.loads(entry.changes)['user'] == 'alice'

    def test_failed_requests_leave_nothing(self, alice):
        before = len(self.entries())
        api(alice).post('/api/v2/tokens/', {'scope': 'nonsense'})
        api(alice).post('/api/v2/tokens/', {'application': 5})
        assert len(self.entries()) == before

    def test_entries_are_readable_in_the_api(self, alice, admin):
        create_token(alice)
        response = api(admin).get('/api/v2/activity_stream/?object1=o_auth2_access_token')
        assert response.status_code == 200 and response.data['count'] == 1
        assert response.data['results'][0]['operation'] == 'create'


@pytest.mark.django_db
class TestManagementCommands:
    def test_create_prints_the_token_once_and_it_works(self, alice, capsys):
        from django.core.management import call_command

        call_command('create_oauth2_token', '--user', 'alice', '--description', 'service')
        plain = capsys.readouterr().out.strip()
        token = OAuth2AccessToken.objects.get(user=alice)
        assert plain and plain not in (token.token, token.description) and token.scope == 'write' and token.description == 'service'
        assert api(token=plain).get('/api/v2/me/').status_code == 200
        entry = ActivityStream.objects.get(object1='o_auth2_access_token')
        assert plain not in entry.changes and token.token not in entry.changes

    def test_create_for_unknown_user(self):
        from django.core.management import CommandError, call_command

        with pytest.raises(CommandError):
            call_command('create_oauth2_token', '--user', 'nobody')

    def test_revoke(self, alice, admin, capsys):
        from django.core.management import call_command

        plain, _ = create_token(alice)
        create_token(admin)
        call_command('revoke_oauth2_tokens', '--user', 'alice')
        out = capsys.readouterr().out
        assert 'revoked 1' in out and plain not in out
        assert api(token=plain).get('/api/v2/me/').status_code == 401
        assert OAuth2AccessToken.objects.filter(user=admin).count() == 1
        call_command('revoke_oauth2_tokens')
        assert not OAuth2AccessToken.objects.exists()


@pytest.mark.django_db
class TestTokenIsNotSearchable:
    """Nobody can find out (a part of) a token or its hash with filters, search or ordering, also not through related fields."""

    LOOKUPS = ['startswith', 'contains', 'icontains', 'regex', 'exact', 'endswith', 'gt', 'lt', 'in']

    def probes(self, plain, token_hash):
        pieces = [plain[:4], plain, token_hash[:10], token_hash, '$sha256$']
        for piece in pieces:
            yield f'search={piece}'
            for lookup in self.LOOKUPS:
                yield f'token__{lookup}={piece}'
                yield f'not__token__{lookup}={piece}'
                yield f'or__token__{lookup}={piece}'
        yield 'order_by=token'
        yield 'order_by=-token'
        yield 'order_by=token,id'

    def urls(self, alice):
        return [
            '/api/v2/tokens/',
            f'/api/v2/users/{alice.pk}/tokens/',
            f'/api/v2/users/{alice.pk}/personal_tokens/',
        ]

    def test_nothing_is_found_through_filters(self, alice, admin):
        plain, data = create_token(alice)
        token_hash = OAuth2AccessToken.objects.get(pk=data['id']).token
        assert token_hash.startswith('$sha256$')
        for client in (api(alice), api(admin)):
            for url in self.urls(alice):
                baseline = client.get(url).data['count']
                nonsense = client.get(f'{url}?search=zzzzzzzzzzzz').data['count']
                for query in self.probes(plain, token_hash):
                    response = client.get(f'{url}?{query}')
                    # a filter on the token is refused or ignored: it never narrows the list down, so it can not tell right from wrong.
                    # (search only looks at the description: a search for the token gives what a search for nonsense gives)
                    assert response.status_code in (200, 400, 403), (url, query, response.status_code)
                    if response.status_code == 200:
                        assert response.data['count'] == (nonsense if query.startswith('search=') else baseline), (url, query)
                    assert plain not in json.dumps(response.data, default=str) and token_hash not in json.dumps(response.data, default=str)

    def test_nothing_is_found_through_related_fields(self, alice, admin):
        plain, data = create_token(alice)
        token_hash = OAuth2AccessToken.objects.get(pk=data['id']).token
        client = api(admin)
        baseline = client.get('/api/v2/users/').data['count']
        for related in ('access_tokens', 'oauth2_provider_oauth2accesstoken', 'oauth2accesstoken'):
            for piece in (plain, plain[:4], token_hash, token_hash[:10]):
                for lookup in ('startswith', 'exact', 'contains', 'icontains'):
                    response = client.get(f'/api/v2/users/?{related}__token__{lookup}={piece}')
                    assert response.status_code in (200, 400, 403), (related, lookup, response.status_code)
                    if response.status_code == 200:
                        assert response.data['count'] == baseline, (related, lookup, piece)
        # other endpoints that point to users
        for url in ('/api/v2/activity_stream/', '/api/v2/organizations/'):
            for query in (f'user__access_tokens__token__startswith={plain[:4]}', f'actor__access_tokens__token__startswith={plain[:4]}'):
                response = client.get(f'{url}?{query}')
                assert response.status_code in (200, 400, 403), (url, query)


@pytest.mark.django_db
class TestApiDocumentation:
    """The OpenAPI output (API explorer) describes tokens as a bearer scheme, offers no OAuth flows and has no OAuth endpoints."""

    def test_schema(self):
        from drf_spectacular.generators import SchemaGenerator

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')  # the schema generator is noisy; only its output is checked here
            schema = SchemaGenerator().get_schema(request=None, public=True)
        schemes = schema['components']['securitySchemes']
        assert schemes['tokenAuth']['type'] == 'http' and schemes['tokenAuth']['scheme'] == 'bearer'
        assert not [s for s in schemes.values() if s['type'] == 'oauth2']
        assert 'password' not in json.dumps(schemes).lower().replace('basic', '')
        paths = list(schema['paths'])
        for path in ('/api/v2/tokens/', '/api/v2/tokens/{id}/', '/api/v2/users/{id}/tokens/', '/api/v2/users/{id}/personal_tokens/'):
            assert path in paths
        assert not [p for p in paths if '/o/' in p or 'well-known' in p or 'applications' in p or 'authorized_tokens' in p]
        assert '$sha256$' not in json.dumps(schema)


@pytest.mark.django_db
class TestLogs:
    def test_token_is_never_logged(self, alice, caplog):
        import logging

        with caplog.at_level(logging.DEBUG):
            plain, data = create_token(alice, description='logged?')
            token_hash = OAuth2AccessToken.objects.get(pk=data['id']).token
            api(token=plain).get('/api/v2/me/')
            api(token='wrong-' + plain).get('/api/v2/me/')
            api(alice).patch(f'/api/v2/tokens/{data["id"]}/', {'scope': 'read'})
            api(token=plain).post('/api/v2/tokens/', {})  # refused: read scope
            api(alice).delete(f'/api/v2/tokens/{data["id"]}/')
        text = caplog.text + ''.join(str(r.__dict__) for r in caplog.records)
        assert plain not in text and token_hash not in text and 'wrong-' + plain not in text


def test_token_type_name_resolves_to_the_token_model():
    """The OPTIONS page of the token endpoints lists the type `o_auth2_access_token`; it must resolve to a model."""
    from awx.main.utils.common import get_model_for_type

    assert get_model_for_type('o_auth2_access_token').__name__ == 'OAuth2AccessToken'
    with pytest.raises(LookupError):
        get_model_for_type('no_such_model')


@pytest.mark.django_db
@pytest.mark.parametrize('who', ['admin', 'alice'])
def test_every_token_endpoint_has_an_options_page_and_lists(alice, admin, who):
    """OPTIONS lists the object types (`o_auth2_access_token`), which are looked up as models; also for the activity stream."""
    _plain, data = create_token(alice)
    user = admin if who == 'admin' else alice
    client = api(user)
    for url in (
        '/api/v2/tokens/',
        f'/api/v2/tokens/{data["id"]}/',
        f'/api/v2/users/{alice.pk}/tokens/',
        f'/api/v2/users/{alice.pk}/personal_tokens/',
        '/api/v2/activity_stream/',
        '/api/v2/',
        '/api/v2/authenticators/',
        '/api/v2/authenticator_maps/',
    ):
        if url.startswith('/api/v2/authenticator') and who != 'admin':
            continue
        options = client.request('options', url)
        assert options.status_code == 200, (url, options.content)
        assert client.get(url).status_code == 200, url
