"""What a webhook destination answers decides if the notification is delivered: 200 to 299 is, everything else fails with the code.
Redirects are followed as is right for the code, never to an address that is not allowed, and never with credentials for another host."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from django.core.mail.message import EmailMessage

import awx.main.notifications.webhook_backend as webhook_backend

BODY = {'text': 'the message'}


class Recorder:
    """A real HTTP server. `routes` maps a path to (code, Location or None); everything is recorded."""

    def __init__(self, routes):
        self.routes, self.requests = routes, []
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                length = int(self.headers.get('Content-Length', 0))
                recorder.requests.append((self.command, self.path, self.rfile.read(length), dict(self.headers)))
                code, location = recorder.routes.get(self.path, (404, None))
                if callable(location):
                    location = location()
                self.send_response(code)
                if location:
                    self.send_header('Location', location)
                self.send_header('Content-Length', '0')
                self.end_headers()

            do_POST = do_PUT = do_GET = handle_any

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, path):
        return f'http://127.0.0.1:{self.port}{path}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def seen(self, path):
        return [r for r in self.requests if r[1] == path]


@pytest.fixture(autouse=True)
def _allow_loopback(settings):
    settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.0/8']
    settings.NOTIFICATION_SEND_TIMEOUT = 10


@pytest.fixture
def servers():
    made = []

    def make(routes):
        made.append(Recorder(routes))
        return made[-1]

    yield make
    for server in made:
        server.close()


def send(url, method='POST', fail_silently=False, **kwargs):
    backend = webhook_backend.WebhookBackend(method, kwargs.pop('headers', {}), fail_silently=fail_silently, **kwargs)
    return backend.send_messages([EmailMessage('subject', BODY, None, [url])])


@pytest.mark.parametrize('code', [200, 201, 202, 204, 250, 299])
def test_every_2xx_code_is_delivered(servers, code):
    server = servers({'/hook': (code, None)})
    assert send(server.url('/hook')) == 1
    assert len(server.requests) == 1


@pytest.mark.parametrize('code', [300, 304, 305, 400, 401, 404, 418, 500, 503])
def test_every_other_code_fails_with_the_code(servers, code):
    server = servers({'/hook': (code, None)})
    with pytest.raises(Exception, match=f'Error sending webhook notification: {code}'):
        send(server.url('/hook'))


def test_a_redirect_that_is_not_followed_says_so(servers):
    server = servers({'/hook': (304, None)})
    with pytest.raises(Exception, match=r'304 \(a redirect that is not followed\)'):
        send(server.url('/hook'))


@pytest.mark.parametrize('code', [301, 302, 307, 308])
@pytest.mark.parametrize('method', ['POST', 'PUT'])
def test_these_redirects_send_the_same_message_again_with_the_same_method(servers, code, method):
    server = servers({'/old': (code, '/new'), '/new': (200, None)})
    assert send(server.url('/old'), method) == 1
    first, second = server.requests
    assert (first[0], first[1]) == (method, '/old') and (second[0], second[1]) == (method, '/new')
    assert json.loads(second[2]) == BODY and second[2] == first[2]


def test_a_303_is_followed_with_get_and_without_the_message(servers):
    server = servers({'/old': (303, '/result'), '/result': (200, None)})
    assert send(server.url('/old')) == 1
    first, second = server.requests
    assert first[0] == 'POST' and json.loads(first[2]) == BODY
    assert second[0] == 'GET' and second[2] == b''
    assert 'Content-Type' not in second[3]


@pytest.mark.parametrize('code', [301, 302, 303, 307, 308])
def test_a_redirect_without_an_address_fails(servers, code):
    server = servers({'/hook': (code, None)})
    with pytest.raises(Exception, match=f'received a {code} redirect to a blank URL'):
        send(server.url('/hook'))


def test_a_redirect_loop_stops(servers):
    server = servers({'/loop': (302, '/loop')})
    with pytest.raises(Exception, match=r'max number of retries \[5\]'):
        send(server.url('/loop'))
    assert len(server.requests) == 5


def test_the_final_code_of_a_redirect_counts(servers):
    server = servers({'/old': (308, '/new'), '/new': (500, None)})
    with pytest.raises(Exception, match='Error sending webhook notification: 500'):
        send(server.url('/old'))


@pytest.mark.parametrize('code', [302, 303, 308])
def test_no_credentials_go_to_another_host(servers, code):
    other = servers({'/there': (200, None)})
    server = servers({'/old': (code, other.url('/there'))})
    send(server.url('/old'), headers={'Authorization': 'Bearer secret-token', 'X-Token': 'secret'}, username='user', password='secret')
    assert 'Authorization' in server.requests[0][3]  # the first request has them
    sent_to_other = other.requests[0][3]
    assert 'Authorization' not in sent_to_other and 'X-Token' not in sent_to_other


def test_credentials_stay_for_a_redirect_on_the_same_host(servers):
    server = servers({'/old': (308, '/new'), '/new': (200, None)})
    send(server.url('/old'), headers={'X-Token': 'secret'}, username='user', password='secret')
    assert all('X-Token' in r[3] and 'Authorization' in r[3] for r in server.requests)


@pytest.mark.parametrize('code', [301, 302, 303, 307, 308])
@pytest.mark.parametrize('target', ['http://169.254.169.254/hook', 'http://10.255.255.1/hook'])
def test_every_hop_is_checked_against_the_allow_list(servers, code, target):
    server = servers({'/old': (code, target)})
    with pytest.raises(Exception, match='blocked'):
        send(server.url('/old'))
    assert len(server.requests) == 1  # nothing was sent to the address that is not allowed


def test_a_redirect_to_an_address_in_the_allow_list_is_followed(servers, settings):
    other = servers({'/there': (200, None)})
    server = servers({'/old': (307, other.url('/there'))})
    settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.1']
    assert send(server.url('/old')) == 1


def test_a_failure_is_only_logged_when_the_backend_is_silent(servers):
    server = servers({'/hook': (302, None)})
    assert send(server.url('/hook'), fail_silently=True) == 0
