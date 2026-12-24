"""
A token with the `read` scope can never change anything. This is the security core of the API tokens, so it is tested on every
URL of the API (not on a list of examples), including views with their own permission classes, and on the websocket.
"""

import re
from unittest import mock

import pytest
from datetime import timedelta

from django.conf import settings
from django.test import override_settings
from django.utils.timezone import now
from django.urls import get_resolver, resolve, URLPattern, URLResolver
from rest_framework.views import APIView as DRFAPIView

from ansible_base.lib.permissions import TokenScopePermission
from ansible_base.oauth2_provider.authentication import LoggedOAuth2Authentication
from ansible_base.oauth2_provider.models import OAuth2AccessToken

from awx.api.generics import APIView as AWXAPIView
from awx.main.models import User
from awx.main.tests.functional.api.test_api_tokens import Client, api, create_token

UNSAFE = ('post', 'put', 'patch', 'delete')

TOKEN_AUTHENTICATION = [LoggedOAuth2Authentication]
if 'ansible_base.authentication' in settings.INSTALLED_APPS:
    from ansible_base.authentication.bearer_authentication import BearerAuthentication

    TOKEN_AUTHENTICATION.append(BearerAuthentication)


def _sample_value(name, regex):
    if name == 'version':
        return 'v2'
    if re.search(r'\[0-9\]|\\d', regex):
        return '1'
    return 'a'


def _simplify(regex):
    """Turn the regular expression of an URL pattern into a URL that matches it (good enough for the patterns of this project)."""
    s = regex
    s = re.sub(r'\(\?P<(\w+)>((?:[^()]|\([^()]*\))*)\)', lambda m: _sample_value(m.group(1), m.group(2)), s)  # named groups
    s = re.sub(r'\(\?:([^()]*)\)\?', '', s)  # optional non capturing groups
    s = re.sub(r'\(\?:([^()]*)\)', lambda m: m.group(1).split('|')[0], s)
    s = s.replace('^', '').replace('$', '').replace('\\Z', '').replace('\\.', '.').replace('\\/', '/')
    return s


def _convert_route(route):
    """path() style route"""
    return re.sub(
        r'<(?:(\w+):)?(\w+)>',
        lambda m: '1' if m.group(1) in ('int', None) else ('00000000-0000-0000-0000-000000000000' if m.group(1) == 'uuid' else 'a'),
        route,
    )


def all_api_urls():
    """(url, callback) for every pattern of the url configuration that can be turned into a URL that resolves to the same view"""
    found = []

    def walk(patterns, prefix):
        for p in patterns:
            if isinstance(p.pattern, type(get_resolver().pattern)) and hasattr(p.pattern, '_regex'):
                piece = _simplify(p.pattern._regex)
            else:
                piece = _convert_route(str(p.pattern))
            if isinstance(p, URLResolver):
                walk(p.url_patterns, prefix + piece)
            elif isinstance(p, URLPattern):
                found.append(('/' + (prefix + piece).lstrip('/'), p.callback))

    walk(get_resolver().url_patterns, '')
    result = []
    for url, callback in found:
        try:
            match = resolve(url)
        except Exception:
            continue
        if match.func is callback:
            result.append((url, callback))
    return result


def view_class(callback):
    return getattr(callback, 'cls', None) or getattr(callback, 'view_class', None)


def accepts_tokens(cls):
    """Does this view authenticate with API tokens at all? (Some views switch authentication off or only allow session or basic authentication.)"""
    return any(issubclass(auth, tuple(TOKEN_AUTHENTICATION)) for auth in cls.authentication_classes)


def checks_token_scope(cls):
    """Every AWX view checks the token scope in check_permissions. Views of the library do it with a permission class."""
    return issubclass(cls, AWXAPIView) or any(isinstance(p, type) and issubclass(p, TokenScopePermission) for p in cls.permission_classes)


@pytest.mark.django_db
class TestWalkAllUrls:
    def test_the_walker_finds_the_api(self):
        urls = [u for u, _cb in all_api_urls() if u.startswith('/api/')]
        assert len(urls) > 250, len(urls)
        for expected in ('/api/v2/tokens/', '/api/v2/job_templates/1/launch/', '/api/v2/users/1/personal_tokens/', '/api/v2/settings/'):
            assert expected in urls

    def test_every_api_view_is_covered_by_the_scope_check(self):
        """Any view of the API that accepts tokens and more than GET must check the token scope: it is an AWX APIView or has the scope permission."""
        problems = []
        for url, callback in all_api_urls():
            cls = view_class(callback)
            if cls is None or not issubclass(cls, DRFAPIView) or not accepts_tokens(cls):
                continue
            if checks_token_scope(cls):
                continue
            methods = {a for a in (getattr(callback, 'actions', {}) or {}).values()} | {m for m in UNSAFE if hasattr(cls, m)}
            if methods & set(UNSAFE):
                problems.append((url, cls))
        assert not problems, f'These views accept tokens and unsafe methods but do not check the token scope: {problems}'

    def test_read_token_cannot_call_any_unsafe_method_anywhere(self, admin):
        """The superuser is the worst case: every permission check of the API would let this user through."""
        plain, _data = create_token(admin, scope='read')
        client = api(token=plain)
        checked = 0
        wrong = []
        for url, callback in all_api_urls():
            if not url.startswith('/api/'):
                continue
            cls = view_class(callback)
            if cls is None or not issubclass(cls, DRFAPIView) or not accepts_tokens(cls):
                continue
            for verb in UNSAFE:
                handler = (
                    mock.patch.object(cls, verb, side_effect=AssertionError(f'{verb} of {cls} was called with a read token'))
                    if hasattr(cls, verb)
                    else mock.MagicMock()
                )
                with handler:
                    response = client.request(verb, url, {}, render=False)
                checked += 1
                if response.status_code == 403:
                    continue
                # A view of the library that does not offer the method at all (only GET, like the API documentation) answers 405 or 406: nothing to change there
                if response.status_code in (405, 406) and not issubclass(cls, AWXAPIView) and not hasattr(cls, verb):
                    continue
                wrong.append((verb, url, response.status_code))
        assert checked > 1000, checked
        assert not wrong, wrong[:20]
        assert OAuth2AccessToken.objects.filter(user=admin).count() == 1

    def test_write_token_is_not_blocked_by_the_scope(self, admin):
        """Control for the test above: with the write scope the same kind of request is not stopped by the token check."""
        plain, _data = create_token(admin, scope='write')
        response = api(token=plain).post('/api/v2/tokens/', {'scope': 'read', 'description': 'made with a write token'})
        assert response.status_code == 201
        assert OAuth2AccessToken.objects.filter(user=admin).count() == 2


@pytest.fixture
def read_token(alice):
    return create_token(alice, scope='read')[0]


@pytest.fixture
def write_token(alice):
    return create_token(alice, scope='write')[0]


@pytest.mark.django_db
class TestReadToken:
    def test_can_read(self, read_token, alice):
        client = api(token=read_token)
        for url in ('/api/v2/me/', '/api/v2/tokens/', f'/api/v2/users/{alice.pk}/', '/api/v2/job_templates/', '/api/v2/settings/'):
            assert client.get(url).status_code == 200, url
        assert client.request('options', '/api/v2/job_templates/').status_code == 200
        assert client.request('head', '/api/v2/job_templates/').status_code == 200

    def test_cannot_change_anything_by_name(self, read_token, alice, organization, job_template):
        organization.admin_role.members.add(alice)
        job_template.execute_role.members.add(alice)
        job_template.admin_role.members.add(alice)
        client = api(token=read_token)
        before = organization.name
        calls = [
            ('post', f'/api/v2/job_templates/{job_template.pk}/launch/', {}),
            ('post', f'/api/v2/job_templates/{job_template.pk}/copy/', {'name': 'copy'}),
            ('patch', f'/api/v2/job_templates/{job_template.pk}/', {'name': 'changed'}),
            ('delete', f'/api/v2/job_templates/{job_template.pk}/', None),
            ('patch', f'/api/v2/organizations/{organization.pk}/', {'name': 'changed'}),
            ('post', '/api/v2/organizations/', {'name': 'new'}),
            ('post', '/api/v2/users/', {'username': 'new', 'password': 'Password-123456'}),
            ('patch', f'/api/v2/users/{alice.pk}/', {'password': 'Password-123456'}),
            ('patch', '/api/v2/settings/all/', {'SESSION_COOKIE_AGE': 1000}),
            ('post', '/api/v2/tokens/', {'scope': 'write'}),
            ('post', f'/api/v2/users/{alice.pk}/personal_tokens/', {'scope': 'write'}),
            ('post', '/api/v2/bulk/job_launch/', {'jobs': [{'unified_job_template': job_template.pk}]}),
            ('post', '/api/v2/ad_hoc_commands/', {}),
            ('post', '/api/v2/role_definitions/', {'name': 'x'}),
        ]
        for verb, url, data in calls:
            response = client.request(verb, url, data)
            assert response.status_code == 403, (verb, url, response.status_code, response.content[:200])
        organization.refresh_from_db()
        assert organization.name == before
        assert not job_template.jobs.exists()
        assert not User.objects.filter(username='new').exists()
        assert OAuth2AccessToken.objects.filter(user=alice).count() == 1

    def test_error_says_why(self, read_token):
        response = api(token=read_token).post('/api/v2/tokens/', {})
        assert response.status_code == 403
        assert 'write' in str(response.data['detail'])

    def test_user_capabilities_are_all_false(self, read_token, write_token, alice, job_template):
        job_template.admin_role.members.add(alice)
        job_template.execute_role.members.add(alice)
        url = f'/api/v2/job_templates/{job_template.pk}/'
        read = api(token=read_token).get(url).data['summary_fields']['user_capabilities']
        assert read and not any(read.values()), read
        write = api(token=write_token).get(url).data['summary_fields']['user_capabilities']
        assert write['edit'] and write['delete']

    def test_cannot_use_a_method_override(self, read_token, alice):
        _plain, data = create_token(alice, scope='write')
        client = Client(token=read_token)
        client.request('get', f'/api/v2/tokens/{data["id"]}/?_method=DELETE')
        client.request('get', f'/api/v2/tokens/{data["id"]}/', HTTP_X_HTTP_METHOD_OVERRIDE='DELETE')
        assert OAuth2AccessToken.objects.filter(pk=data['id']).exists()

    def test_view_with_its_own_check_permissions(self, read_token, alice, workflow_job_template):
        """WorkflowJobTemplateNodeCreateApproval has permission_classes = [] and its own check_permissions: the scope is still enforced."""
        from awx.main.models import WorkflowJobTemplateNode

        workflow_job_template.admin_role.members.add(alice)
        node = WorkflowJobTemplateNode.objects.create(workflow_job_template=workflow_job_template)
        write = create_token(alice, scope='write')[0]
        url = f'/api/v2/workflow_job_template_nodes/{node.pk}/create_approval_template/'
        assert api(token=read_token).post(url, {'name': 'approve', 'timeout': 0}).status_code == 403
        node.refresh_from_db()
        assert node.unified_job_template is None
        # the write token goes through, so the test above fails for the right reason
        assert api(token=write).post(url, {'name': 'approve', 'timeout': 0}).status_code == 201

    @pytest.mark.parametrize('scope', ['openid', 'roles', 'openid roles'])
    def test_token_without_read_or_write_cannot_even_read(self, alice, scope):
        _plain, data = create_token(alice)
        OAuth2AccessToken.objects.filter(pk=data['id']).update(scope=scope)
        assert api(token=_plain).get('/api/v2/me/').status_code == 403

    def test_scope_changes_apply_at_once(self, alice):
        plain, data = create_token(alice, scope='write')
        assert api(token=plain).post('/api/v2/tokens/', {}).status_code == 201
        assert api(alice).patch(f'/api/v2/tokens/{data["id"]}/', {'scope': 'read'}).status_code == 200
        assert api(token=plain).post('/api/v2/tokens/', {}).status_code == 403
        assert api(token=plain).get('/api/v2/me/').status_code == 200
        # a read token cannot give itself the write scope
        assert api(token=plain).patch(f'/api/v2/tokens/{data["id"]}/', {'scope': 'write'}).status_code == 403
        assert OAuth2AccessToken.objects.get(pk=data['id']).scope == 'read'

    def test_basic_and_session_requests_have_no_scope(self, alice, organization):
        organization.admin_role.members.add(alice)
        # a user who is logged in (session or basic) is not limited by token scopes
        assert api(alice).patch(f'/api/v2/organizations/{organization.pk}/', {'description': 'ok'}).status_code == 200


@pytest.mark.django_db
class TestTokenAndUserState:
    def test_inactive_user(self, alice):
        plain, _ = create_token(alice)
        User.objects.filter(pk=alice.pk).update(is_active=False)
        assert api(token=plain).get('/api/v2/me/').status_code == 401

    def test_external_user(self, alice):
        """Users of an external login provider can not use tokens, unless the setting allows it."""
        plain, _ = create_token(alice)
        with mock.patch('ansible_base.oauth2_provider.utils.is_external_account', return_value=mock.Mock(name='okta')):
            assert api(token=plain).get('/api/v2/me/').status_code == 403
            with override_settings(ALLOW_OAUTH2_FOR_EXTERNAL_USERS=True):
                assert api(token=plain).get('/api/v2/me/').status_code == 200
        assert api(token=plain).get('/api/v2/me/').status_code == 200

    def test_external_user_cannot_create_a_token(self, alice):
        with mock.patch('ansible_base.oauth2_provider.models.access_token.is_external_account', return_value=mock.Mock(name='okta')):
            response = api(alice).post('/api/v2/tokens/', {})
            assert response.status_code == 403
            assert not OAuth2AccessToken.objects.exists()
            with override_settings(ALLOW_OAUTH2_FOR_EXTERNAL_USERS=True):
                assert api(alice).post('/api/v2/tokens/', {}).status_code == 201


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
class TestWebsocket:
    """The websocket authenticates with the API's authentication classes. Tokens need to be valid and have the read (or write) scope."""

    @staticmethod
    async def connect(token_header):
        from channels.testing.websocket import WebsocketCommunicator

        from awx.main.utils.websocket_auth import DrfAuthMiddleware

        async def accepting_app(scope, receive, send):
            assert scope['user'].is_authenticated
            await receive()  # websocket.connect
            await send({'type': 'websocket.accept'})
            await receive()  # websocket.disconnect

        communicator = WebsocketCommunicator(DrfAuthMiddleware(accepting_app), '/websocket/')
        communicator.scope['headers'] = [(b'authorization', token_header.encode())]
        communicator.scope['session'] = {}
        connected, _ = await communicator.connect()
        if connected:
            await communicator.disconnect()
        return connected

    @staticmethod
    async def make(user, scope='write'):
        from asgiref.sync import sync_to_async

        return await sync_to_async(lambda: create_token(user, scope=scope)[0])()

    async def test_read_and_write_tokens_connect(self, alice):
        for scope in ('read', 'write', 'read write'):
            assert await self.connect(f'Bearer {await self.make(alice, scope)}') is True

    async def test_no_token_wrong_token(self, alice):
        assert await self.connect('Bearer nonsense') is False

    async def test_token_without_read_scope(self, alice):
        from asgiref.sync import sync_to_async

        plain, data = await sync_to_async(lambda: create_token(alice))()
        await sync_to_async(OAuth2AccessToken.objects.filter(pk=data['id']).update)(scope='openid')
        assert await self.connect(f'Bearer {plain}') is False

    async def test_expired_token(self, alice):
        from asgiref.sync import sync_to_async

        plain, data = await sync_to_async(lambda: create_token(alice))()
        await sync_to_async(OAuth2AccessToken.objects.filter(pk=data['id']).update)(expires=now() - timedelta(seconds=1))
        assert await self.connect(f'Bearer {plain}') is False

    async def test_inactive_user(self, alice):
        from asgiref.sync import sync_to_async

        plain = await self.make(alice)
        await sync_to_async(User.objects.filter(pk=alice.pk).update)(is_active=False)
        assert await self.connect(f'Bearer {plain}') is False

    async def test_nothing_can_be_changed_through_the_consumer(self):
        """The consumer only subscribes to groups: it has no handler that writes to the database."""
        import inspect

        from awx.main.consumers import EventConsumer

        source = inspect.getsource(EventConsumer)
        for forbidden in ('.save(', '.delete(', '.create(', '.update(', 'bulk_create'):
            assert forbidden not in source
