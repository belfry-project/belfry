"""A session made by an external login method ends when that method can no longer be used."""

import asyncio
import json

import pytest
from django.contrib.auth import BACKEND_SESSION_KEY
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from ansible_base.authentication.models import Authenticator, AuthenticatorUser

from awx.main.tests.functional.external_auth.conftest import OKTA

pytestmark = pytest.mark.django_db

ME = '/api/v2/me/'


def signed_in(client):
    return client.get(ME).status_code == 200


def login(client, idp, authenticator, **kwargs):
    resp = idp.login(client, authenticator, **kwargs)
    assert resp.status_code == 302 and 'auth_failed' not in resp['Location'], resp['Location']


def link_of(user, authenticator, uid):
    return AuthenticatorUser.objects.create(user=user, uid=uid, provider=authenticator)


def patch(client, url, data):
    return client.patch(url, json.dumps(data), content_type='application/json')


def forget_which_method(client):
    """A session as made by 1.4.2: it says nothing about the login method."""
    from awx.external_auth import session as login_sessions

    store = client.session
    store.pop(login_sessions.SESSION_KEY, None)
    store.save()


class TestDisabledOrRemoved:
    def test_session_ends_when_the_method_is_disabled(self, client, idp, authenticator):
        login(client, idp, authenticator)
        assert signed_in(client)
        authenticator.enabled = False
        authenticator.save()
        assert client.get(ME).status_code == 401
        authenticator.enabled = True
        authenticator.save()
        assert client.get(ME).status_code == 401  # the session is gone, switching the method on again does not bring it back

    def test_session_ends_when_the_link_is_removed(self, client, idp, authenticator):
        login(client, idp, authenticator)
        assert signed_in(client)
        AuthenticatorUser.objects.filter(user__username='alice').delete()
        assert client.get(ME).status_code == 401

    def test_session_ends_when_the_method_is_deleted(self, client, idp, authenticator):
        login(client, idp, authenticator)
        user = User.objects.get(username='alice')
        AuthenticatorUser.objects.filter(user=user).delete()
        Authenticator.objects.filter(pk=authenticator.pk).delete()
        assert client.get(ME).status_code == 401

    def test_local_session_of_a_linked_user_is_not_touched(self, client, idp, authenticator, admin):
        link_of(admin, authenticator, 'admin-uid')
        client.force_login(admin)
        authenticator.enabled = False
        authenticator.save()
        assert signed_in(client)


class TestSeveralMethods:
    def test_session_belongs_to_the_method_it_was_made_with(self, client, idp, authenticator, make_authenticator):
        second = make_authenticator(OKTA, idp, name='second')
        login(client, idp, authenticator)
        user = User.objects.get(username='alice')
        link_of(user, second, 'alice-at-second')
        assert signed_in(client)
        second.enabled = False
        second.save()
        assert signed_in(client)  # made with the first method, which still works
        authenticator.enabled = False
        authenticator.save()
        second.enabled = True
        second.save()
        assert client.get(ME).status_code == 401  # the user has a link to an enabled method, but the session was made with the first

    def test_other_users_sessions_stay(self, client, idp, authenticator, admin):
        from django.test import Client

        login(client, idp, authenticator)
        other = Client()
        other.force_login(admin)
        AuthenticatorUser.objects.all().delete()
        assert client.get(ME).status_code == 401
        assert other.get(ME).status_code == 200


class TestSessionsOfTheOldVersion:
    def test_session_without_method_stays_while_a_linked_method_is_enabled(self, client, idp, authenticator):
        login(client, idp, authenticator)
        forget_which_method(client)
        assert signed_in(client)

    def test_session_without_method_ends_when_all_linked_methods_are_off(self, client, idp, authenticator, make_authenticator):
        second = make_authenticator(OKTA, idp, name='second')
        login(client, idp, authenticator)
        link_of(User.objects.get(username='alice'), second, 'alice-at-second')
        forget_which_method(client)
        authenticator.enabled = False
        authenticator.save()
        assert signed_in(client)  # still linked to an enabled method
        second.enabled = False
        second.save()
        assert client.get(ME).status_code == 401

    def test_session_without_method_ends_when_there_is_no_link(self, client, idp, authenticator):
        login(client, idp, authenticator)
        forget_which_method(client)
        AuthenticatorUser.objects.all().delete()
        assert client.get(ME).status_code == 401

    def test_local_session_does_not_need_a_method(self, client, admin):
        client.force_login(admin)
        assert client.session.get(BACKEND_SESSION_KEY)
        assert signed_in(client)


class TestCost:
    def test_the_check_is_one_query_and_not_repeated_within_the_cache_time(self, client, idp, authenticator):
        from unittest import mock

        from awx.external_auth import session as login_sessions

        login(client, idp, authenticator)
        login_sessions.forget_checked()
        with mock.patch.object(login_sessions, '_still_linked', wraps=login_sessions._still_linked) as check:
            with CaptureQueriesContext(connection) as cold:
                assert signed_in(client)
            with CaptureQueriesContext(connection) as warm:
                assert signed_in(client) and signed_in(client)
        assert check.call_count == 1  # one check for three requests
        if len(cold):  # the query log is not filled by every database engine of the tests
            links = lambda captured: [q for q in captured.captured_queries if 'authenticatoruser' in q['sql'].lower() and q['sql'].startswith('SELECT 1 AS')]  # noqa: E731
            print('QUERIES per /me request: all', len(cold), 'of which on the links of users', len(links(cold)), 'then', len(links(warm)))
            assert len(links(cold)) == 1 and not links(warm)

    def test_the_cache_is_cleared_in_this_process_when_a_method_changes(self, client, idp, authenticator):
        login(client, idp, authenticator)
        assert signed_in(client) and signed_in(client)
        authenticator.enabled = False
        authenticator.save()
        assert client.get(ME).status_code == 401


class TestApiTokens:
    def test_a_token_does_not_depend_on_the_session_rules(self, client, idp, authenticator, settings):
        from django.test import Client

        from awx.main.tests.functional.api.test_api_token_scopes import create_token

        settings.ALLOW_OAUTH2_FOR_EXTERNAL_USERS = True
        login(client, idp, authenticator)
        user = User.objects.get(username='alice')
        plain, _ = create_token(user, scope='read')
        authenticator.enabled = False
        authenticator.save()
        assert client.get(ME).status_code == 401
        assert Client().get(ME, HTTP_AUTHORIZATION=f'Bearer {plain}').status_code == 200
        # a request that has both the old cookie and a token is treated as the token request
        cookie_and_token = Client()
        cookie_and_token.cookies = client.cookies
        assert cookie_and_token.get(ME, HTTP_AUTHORIZATION=f'Bearer {plain}').status_code == 200


class TestLocalLoginDisabled:
    def test_own_method_cannot_be_switched_off_without_another_way_in(self, client, idp, authenticator, settings, make_authenticator):
        from awx.external_auth.backend import allow_removing_last_authenticator  # noqa: F401

        settings.DISABLE_LOCAL_AUTH = True
        second = make_authenticator(OKTA, idp, name='second')
        login(client, idp, authenticator)
        user = User.objects.get(username='alice')
        User.objects.filter(pk=user.pk).update(is_superuser=True)
        url = f'/api/v2/authenticators/{authenticator.pk}/'
        cfg = client.get(url).json()['configuration']
        resp = patch(client, url, {'enabled': False, 'configuration': cfg})
        assert resp.status_code == 400, resp.content
        assert 'signed in with this login method' in resp.content.decode()
        assert client.delete(url).status_code in (400, 409)
        authenticator.refresh_from_db()
        assert authenticator.enabled and signed_in(client)
        # with a second link, it can be switched off: the admin can come back through the other method
        link_of(user, second, 'alice-at-second')
        assert patch(client, url, {'enabled': False, 'configuration': cfg}).status_code == 200
        assert client.get(ME).status_code == 401

    @pytest.mark.parametrize('value', ['False', 'FALSE', 'false', '0', 0])
    def test_the_guard_reads_false_like_the_field_does(self, client, idp, authenticator, settings, make_authenticator, value):
        settings.DISABLE_LOCAL_AUTH = True
        make_authenticator(OKTA, idp, name='second')
        login(client, idp, authenticator)
        User.objects.filter(username='alice').update(is_superuser=True)
        url = f'/api/v2/authenticators/{authenticator.pk}/'
        cfg = client.get(url).json()['configuration']
        assert patch(client, url, {'enabled': value, 'configuration': cfg}).status_code == 400
        authenticator.refresh_from_db()
        assert authenticator.enabled

    def test_a_session_of_1_4_2_is_guarded_too(self, client, idp, authenticator, settings, make_authenticator):
        settings.DISABLE_LOCAL_AUTH = True
        second = make_authenticator(OKTA, idp, name='second')
        login(client, idp, authenticator)
        User.objects.filter(username='alice').update(is_superuser=True)
        forget_which_method(client)
        url = f'/api/v2/authenticators/{authenticator.pk}/'
        cfg = client.get(url).json()['configuration']
        assert patch(client, url, {'enabled': False, 'configuration': cfg}).status_code == 400
        link_of(User.objects.get(username='alice'), second, 'alice-at-second')  # now there is another way in
        assert patch(client, url, {'enabled': False, 'configuration': cfg}).status_code == 200

    def test_another_method_can_be_switched_off(self, client, idp, authenticator, settings, make_authenticator):
        settings.DISABLE_LOCAL_AUTH = True
        second = make_authenticator(OKTA, idp, name='second')
        login(client, idp, authenticator)
        User.objects.filter(username='alice').update(is_superuser=True)
        url = f'/api/v2/authenticators/{second.pk}/'
        cfg = client.get(url).json()['configuration']
        assert patch(client, url, {'enabled': False, 'configuration': cfg}).status_code == 200
        assert signed_in(client)


@pytest.mark.django_db(transaction=True)
class TestWebsocket:
    @staticmethod
    def connect(cookie):
        from channels.testing.websocket import WebsocketCommunicator

        from awx.main.utils.websocket_auth import DrfAuthMiddlewareStack

        async def accepting_app(scope, receive, send):
            await receive()
            await send({'type': 'websocket.accept'})
            await receive()

        async def run():
            communicator = WebsocketCommunicator(DrfAuthMiddlewareStack(accepting_app), '/websocket/')
            communicator.scope['headers'] = [(b'cookie', f'awx_sessionid={cookie}'.encode())]
            connected, _ = await communicator.connect()
            if connected:
                await communicator.disconnect()
            return connected

        return asyncio.run(run())

    def test_session_of_a_disabled_method_cannot_connect(self, client, idp, authenticator):
        login(client, idp, authenticator)
        assert signed_in(client)  # the first request after the login rewrites the backend name of the session
        cookie = client.cookies['awx_sessionid'].value
        assert self.connect(cookie) is True
        authenticator.enabled = False
        authenticator.save()
        assert self.connect(cookie) is False

    def test_connected_websocket_is_closed(self, client, idp, authenticator):
        from unittest import mock

        from awx.main.consumers import EventConsumer

        login(client, idp, authenticator)
        assert signed_in(client)
        consumer = EventConsumer()
        session = client.session
        session.get('x')  # the websocket stack loads the session before the consumer runs
        consumer.scope = {'user': AuthenticatorUser.objects.get(provider=authenticator).user, 'session': session, 'cookies': {}}
        consumer.send_json = mock.AsyncMock()
        consumer.send = mock.AsyncMock()
        consumer.close = mock.AsyncMock()

        async def run():
            await consumer.internal_message({'text': 'one'})
            authenticator.enabled = False
            await database_sync_to_async(authenticator.save)()  # clears what was remembered in this process
            await consumer.internal_message({'text': 'two'})

        from channels.db import database_sync_to_async

        asyncio.run(run())
        assert [c.args[0] for c in consumer.send.call_args_list] == ['one']
        consumer.close.assert_awaited_once()
