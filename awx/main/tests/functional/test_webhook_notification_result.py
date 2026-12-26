"""What a notification is marked as, after it was sent by the task: successful only when something was delivered."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from awx.main.models import Notification, NotificationTemplate
from awx.main.tasks.system import send_notifications


@pytest.fixture
def destination():
    """A real HTTP server that keeps what it received and answers with the code that is set in `answer`."""
    received, answer = [], {'code': 200}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            self.send_response(answer['code'])
            self.send_header('Content-Length', '0')
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_port}/hook', received, answer
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def _allow_loopback(settings):
    settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.0/8']


def pending_webhook(organization, url, body):
    template = NotificationTemplate.objects.create(
        name='hook',
        organization=organization,
        notification_type='webhook',
        notification_configuration=dict(url=url, http_method='POST', username='', password='', headers={}, disable_ssl_verification=False),
    )
    return Notification.objects.create(
        notification_template=template, status='pending', notification_type='webhook', recipients=url, subject='subject', body=body
    )


@pytest.mark.django_db
def test_a_body_that_is_valid_json_is_sent(organization, destination):
    url, received, _ = destination
    n = pending_webhook(organization, url, '{"text": "He said \\"hi\\""}')
    send_notifications([n.pk])
    n.refresh_from_db()
    assert (n.status, n.notifications_sent, n.error) == ('successful', 1, '')
    assert [json.loads(r) for r in received] == [{'text': 'He said "hi"'}]


@pytest.mark.django_db
def test_a_body_that_is_not_valid_json_fails_with_the_reason_and_sends_nothing(organization, destination):
    url, received, _ = destination
    n = pending_webhook(organization, url, '{"text": "He said "hi""}')
    send_notifications([n.pk])
    n.refresh_from_db()
    assert n.status == 'failed' and n.notifications_sent == 0
    assert 'not valid JSON' in n.error and 'line 1 column' in n.error and 'tojson' in n.error
    assert received == []


@pytest.mark.django_db
@pytest.mark.parametrize('code', [302, 304, 400, 500])
def test_a_destination_that_does_not_accept_the_message_fails_the_notification_with_the_code(organization, destination, code):
    url, received, answer = destination
    answer['code'] = code
    n = pending_webhook(organization, url, '{"text": "x"}')
    send_notifications([n.pk])
    n.refresh_from_db()
    assert n.status == 'failed' and n.notifications_sent == 0
    assert f'Error sending webhook notification: {code}' in n.error or f'received a {code} redirect to a blank URL' in n.error


@pytest.mark.django_db
@pytest.mark.parametrize('code', [200, 204, 299])
def test_a_destination_that_accepts_the_message_gets_a_successful_notification(organization, destination, code):
    url, received, answer = destination
    answer['code'] = code
    n = pending_webhook(organization, url, '{"text": "x"}')
    send_notifications([n.pk])
    n.refresh_from_db()
    assert (n.status, n.notifications_sent) == ('successful', 1)


@pytest.mark.django_db
@pytest.mark.parametrize(
    'kind, config',
    [
        ('slack', dict(token='xoxb-synthetic', channels=[])),
        ('twilio', dict(account_sid='AC1', account_token='synthetic', from_number='+31000000', to_numbers=[])),
    ],
)
def test_a_notification_that_went_to_nobody_is_not_successful(organization, kind, config):
    template = NotificationTemplate.objects.create(name=kind, organization=organization, notification_type=kind, notification_configuration=config)
    n = Notification.objects.create(notification_template=template, status='pending', notification_type=kind, recipients='[]', subject='s', body='b')
    send_notifications([n.pk])
    n.refresh_from_db()
    assert n.status == 'failed' and n.notifications_sent == 0
    assert 'nobody' in n.error and 'recipient' in n.error
