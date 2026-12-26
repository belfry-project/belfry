"""A notification may fail, but it may never hang: every backend gives up on a destination that accepts the connection and never answers."""

import functools
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from django.core.mail import EmailMessage

import awx.main.notifications.awssns_backend as awssns_backend
import awx.main.notifications.grafana_backend as grafana_backend
import awx.main.notifications.irc_backend as irc_backend
import awx.main.notifications.mattermost_backend as mattermost_backend
import awx.main.notifications.rocketchat_backend as rocketchat_backend
import awx.main.notifications.slack_backend as slack_backend
import awx.main.notifications.twilio_backend as twilio_backend
import awx.main.notifications.webhook_backend as webhook_backend
from awx.main.notifications.email_backend import CustomEmailBackend

SECRET = 'SECRETTOKEN123'
LIMIT = 1  # NOTIFICATION_SEND_TIMEOUT used by the tests, in seconds
# What a send may take at most: the limit, the connect cap of 10 seconds is not reached on localhost
BOUND = 6


@pytest.fixture(autouse=True)
def short_timeout(settings):
    settings.NOTIFICATION_SEND_TIMEOUT = LIMIT
    settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.0/8']


@pytest.fixture
def silent_server():
    """A real local server that accepts connections and never answers."""
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(50)
    connections = []

    def accept():
        while True:
            try:
                connections.append(listener.accept()[0])
            except OSError:
                return

    threading.Thread(target=accept, daemon=True).start()
    yield listener.getsockname()[1]
    listener.close()
    for c in connections:
        c.close()


def send_bounded(send, *, bound=BOUND):
    """Run send() in a thread. A send that is still running after `bound` seconds is a hang, reported as a failure
    instead of blocking the test run. Returns (seconds, exception or None)."""
    outcome = {}

    def target():
        started = time.monotonic()
        try:
            outcome['result'] = send()
        except BaseException as e:  # reported to the test
            outcome['error'] = e
        outcome['seconds'] = time.monotonic() - started

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(bound)
    assert not thread.is_alive(), f'the send was still blocked after {bound} seconds'
    return outcome['seconds'], outcome.get('error')


def assert_failed_in_time(send, *, forbidden=()):
    seconds, error = send_bounded(send)
    assert error is not None, 'a destination that never answers must make the send fail'
    assert seconds < BOUND
    for text in (SECRET, *forbidden):
        assert text not in str(error), 'the error text must not hold secrets'
    return error


def url_messages(port):
    return [EmailMessage('subject', {'started': '2024-01-01T00:00:00Z'}, None, [f'http://127.0.0.1:{port}/hook/{SECRET}'])]


def test_webhook_times_out(silent_server):
    backend = webhook_backend.WebhookBackend('POST', {})
    error = assert_failed_in_time(lambda: backend.send_messages(url_messages(silent_server)))
    assert 'did not answer in time' in str(error)


def test_mattermost_times_out(silent_server):
    backend = mattermost_backend.MattermostBackend()
    error = assert_failed_in_time(lambda: backend.send_messages(url_messages(silent_server)))
    assert 'did not answer in time' in str(error)


def test_rocketchat_times_out(silent_server):
    backend = rocketchat_backend.RocketChatBackend()
    error = assert_failed_in_time(lambda: backend.send_messages(url_messages(silent_server)))
    assert 'did not answer in time' in str(error)


def test_grafana_times_out(silent_server):
    backend = grafana_backend.GrafanaBackend('key')
    error = assert_failed_in_time(lambda: backend.send_messages(url_messages(silent_server)), forbidden=('Bearer',))
    assert 'did not answer in time' in str(error)


def test_webhook_redirects_share_one_budget():
    """Every hop answers just inside the time of one request; five hops together must still stop at the budget."""

    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', 0)))
            time.sleep(0.4)
            self.send_response(307)
            self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/again/{SECRET}')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        backend = webhook_backend.WebhookBackend('POST', {})
        # one hop is 0.4 s, five hops would be 2 s: with a budget of 1 second the send must stop after about three hops
        seconds, error = send_bounded(lambda: backend.send_messages(url_messages(server.server_port)))
    finally:
        server.shutdown()
        server.server_close()
    assert error is not None
    assert SECRET not in str(error)
    assert seconds < 1.9


def test_webhook_fail_silently_does_not_raise(silent_server):
    backend = webhook_backend.WebhookBackend('POST', {}, fail_silently=True)
    seconds, error = send_bounded(lambda: backend.send_messages(url_messages(silent_server)))
    assert error is None
    assert seconds < BOUND


def test_twilio_times_out(silent_server):
    class LocalClient(twilio_backend.Client):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.api.base_url = f'http://127.0.0.1:{silent_server}'

    backend = twilio_backend.TwilioBackend('AC' + 'x' * 32, 'token-secret')
    message = SimpleNamespace(to=['+31600000000'], from_email='+31600000001', subject='subject')
    original = twilio_backend.Client
    twilio_backend.Client = LocalClient
    try:
        error = assert_failed_in_time(lambda: backend.send_messages([message]), forbidden=('AC' + 'x' * 32, 'token-secret'))
    finally:
        twilio_backend.Client = original
    assert 'did not answer in time' in str(error)


def test_twilio_failure_is_a_readable_error_without_secrets():
    """A bare `raise` outside of an except block gave 'No active exception to reraise'."""

    class Broken:
        class messages:
            @staticmethod
            def create(**kwargs):
                raise twilio_backend.TwilioRestException(401, 'https://api.twilio.com/2010-04-01/Accounts/ACsecretsid/Messages.json', 'Authenticate', 20003)

    backend = twilio_backend.TwilioBackend('ACsecretsid', 'token')
    message = SimpleNamespace(to=['+31600000000'], from_email='+31600000001', subject='subject')
    original = twilio_backend.Client
    twilio_backend.Client = lambda *a, **k: Broken()
    try:
        with pytest.raises(Exception) as caught:
            backend.send_messages([message])
    finally:
        twilio_backend.Client = original
    assert 'No active exception' not in str(caught.value)
    assert 'status 401' in str(caught.value)
    assert 'ACsecretsid' not in str(caught.value)


def test_irc_tls_handshake_times_out(silent_server):
    """The server accepts the connection and never finishes the TLS handshake."""
    backend = irc_backend.IrcBackend('127.0.0.1', silent_server, 'nick', 'pw', True)
    message = SimpleNamespace(subject='subject', recipients=lambda: ['someone'])
    assert_failed_in_time(lambda: backend.send_messages([message]), forbidden=('pw',))


def test_irc_without_welcome_is_a_failure(silent_server):
    """The server accepts the connection and never welcomes the client: this used to end as successful, with 0 sent."""
    backend = irc_backend.IrcBackend('127.0.0.1', silent_server, 'nick', '', False)
    message = SimpleNamespace(subject='subject', recipients=lambda: ['someone'])
    error = assert_failed_in_time(lambda: backend.send_messages([message]))
    assert 'not delivered' in str(error)


def test_slack_times_out(silent_server, monkeypatch):
    monkeypatch.setattr(slack_backend, 'WebClient', functools.partial(slack_backend.WebClient, base_url=f'http://127.0.0.1:{silent_server}/'))
    backend = slack_backend.SlackBackend('xoxb-secret-token')
    message = SimpleNamespace(subject='subject', recipients=lambda: ['#random'])
    assert_failed_in_time(lambda: backend.send_messages([message]), forbidden=('xoxb-secret-token',))


def test_sns_times_out(silent_server):
    """botocore waits 60 seconds to connect, 60 to read and tries 5 times, unless it is told otherwise."""
    backend = awssns_backend.AWSSNSBackend('us-east-1', 'AKIAFAKEFAKEFAKEFAKE', 'fake-secret-key', '')
    config = backend.client.meta.config
    assert config.connect_timeout == LIMIT
    assert config.read_timeout == LIMIT
    assert config.retries['total_max_attempts'] == 2

    # the same configuration against a server that never answers
    import boto3

    client = boto3.session.Session().client(
        'sns',
        region_name='us-east-1',
        aws_access_key_id='AKIAFAKEFAKEFAKEFAKE',
        aws_secret_access_key='fake-secret-key',
        endpoint_url=f'http://127.0.0.1:{silent_server}',
        config=config,
    )
    backend.client = client
    message = EmailMessage('subject', '{}', None, ['arn:aws:sns:us-east-1:111111111111:topic'])
    assert_failed_in_time(lambda: backend.send_messages([message]), forbidden=('fake-secret-key',))


def test_email_times_out(silent_server):
    backend = CustomEmailBackend('127.0.0.1', silent_server, 'user', 'password', False, False, timeout=LIMIT)
    message = EmailMessage('subject', 'body', 'from@example.org', ['to@example.org'])
    assert_failed_in_time(lambda: backend.send_messages([message]), forbidden=('password',))


@pytest.mark.parametrize('recipient', ['C123,1700000000.1,extra', 'C123,1700000000.1'])
def test_slack_recipient_with_more_commas_does_not_crash(monkeypatch, recipient):
    """'channel,thread' is the form; more commas used to end in 'too many values to unpack'."""
    posted = []
    client = SimpleNamespace(chat_postMessage=lambda **kwargs: posted.append(kwargs) or {'ok': True})
    monkeypatch.setattr(slack_backend, 'WebClient', lambda *a, **k: client)
    backend = slack_backend.SlackBackend('token')
    message = SimpleNamespace(subject='subject', recipients=lambda: [recipient])
    assert backend.send_messages([message]) == 1
    assert posted[0]['channel'] == 'C123'
    assert posted[0]['thread_ts'] == recipient.split(',', 1)[1]


def test_irc_keeps_to_the_send_timeout_of_the_setting(silent_server, settings):
    """The whole send, the wait for the welcome of the server included, takes the time of NOTIFICATION_SEND_TIMEOUT, not a fixed minute."""
    settings.NOTIFICATION_SEND_TIMEOUT = 3
    backend = irc_backend.IrcBackend('127.0.0.1', silent_server, 'nick', '', False)
    message = SimpleNamespace(subject='subject', recipients=lambda: ['someone'])
    seconds, error = send_bounded(lambda: backend.send_messages([message]), bound=8)
    assert error is not None and 'not delivered' in str(error)
    assert 2.5 < seconds < 5
