"""The notification goes to the address that was checked, not to the answer of a second name lookup.

Real servers on 127.0.0.1 (allowed by the allow list in these tests) and on 127.0.0.2 (the address a changing name moves to).
Both listen on the same port, so a request that goes to the wrong address reaches the other server.
"""

import datetime
import http.server
import socket
import ssl
import threading
from unittest import mock

import pytest
from django.core.mail.message import EmailMessage

import awx.main.notifications.webhook_backend as webhook_backend

NAME = 'hook.example.test'
real_getaddrinfo = socket.getaddrinfo


class Recorder:
    def __init__(self, address, port=0, redirect_to=None, tls=None):
        recorder = self
        self.requests = []
        self.redirect_to = redirect_to

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', 0)))
                recorder.requests.append((self.path, self.headers.get('Host')))
                if recorder.redirect_to and self.path == '/start':
                    self.send_response(301)
                    self.send_header('Location', recorder.redirect_to)
                else:
                    self.send_response(200)
                self.send_header('Content-Length', '0')
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer((address, port), Handler)
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*tls)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def servers():
    """The server of the checked address, and the server of the address the name moves to, on one port."""
    made = []
    try:
        first = Recorder('127.0.0.1')
        made.append(first)
        try:
            second = Recorder('127.0.0.2', first.port)
        except OSError:
            pytest.skip('127.0.0.2 is not available')
        made.append(second)
        yield first, second
    finally:
        for server in made:
            server.close()


class Names:
    """A name server that changes its answer: `answers` are used one per lookup, the last one stays."""

    def __init__(self, **answers):
        self.answers = {name: list(values) for name, values in answers.items()}
        self.lookups = []

    def __call__(self, host, port, *args, **kwargs):
        if host in self.answers:
            self.lookups.append(host)
            values = self.answers[host]
            ip = values.pop(0) if len(values) > 1 else values[0]
            ips = ip if isinstance(ip, list) else [ip]
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (one, port)) for one in ips]
        return real_getaddrinfo(host, port, *args, **kwargs)


def send(url, allow=('127.0.0.1/32',), **kwargs):
    backend = webhook_backend.WebhookBackend('POST', None, **kwargs)
    message = EmailMessage('subject', {'text': 'body'}, [], [url])
    with mock.patch('awx.main.notifications.url_validation.settings') as settings:
        settings.NOTIFICATION_IP_ALLOW_LIST = list(allow)
        return backend.send_messages([message])


def test_a_name_that_changes_after_the_check_does_not_matter(servers):
    first, second = servers
    names = Names(**{NAME: ['127.0.0.1', '127.0.0.2']})
    with mock.patch('socket.getaddrinfo', names):
        assert send(f'http://{NAME}:{first.port}/hook') == 1
    assert first.requests == [('/hook', f'{NAME}:{first.port}')]  # the Host header keeps the name
    assert second.requests == []


@pytest.mark.parametrize('kind', ['mattermost', 'rocketchat', 'grafana'])
def test_the_other_backends_with_a_url_are_pinned_too(servers, kind):
    from awx.main.notifications.grafana_backend import GrafanaBackend
    from awx.main.notifications.mattermost_backend import MattermostBackend
    from awx.main.notifications.rocketchat_backend import RocketChatBackend

    first, second = servers
    backend = {'mattermost': MattermostBackend(), 'rocketchat': RocketChatBackend(), 'grafana': GrafanaBackend('key')}[kind]
    message = EmailMessage('subject', 'body', [], [f'http://{NAME}:{first.port}'])
    with (
        mock.patch('socket.getaddrinfo', Names(**{NAME: ['127.0.0.1', '127.0.0.2']})),
        mock.patch('awx.main.notifications.url_validation.settings') as settings,
    ):
        settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.1/32']
        assert backend.send_messages([message]) == 1
    assert len(first.requests) == 1 and second.requests == []


def test_every_hop_of_a_redirect_is_pinned(servers):
    first, second = servers
    first.redirect_to = f'http://hop.example.test:{first.port}/final'
    names = Names(**{NAME: ['127.0.0.1', '127.0.0.2'], 'hop.example.test': ['127.0.0.1', '127.0.0.2']})
    with mock.patch('socket.getaddrinfo', names):
        assert send(f'http://{NAME}:{first.port}/start') == 1
    assert first.requests == [('/start', f'{NAME}:{first.port}'), ('/final', f'hop.example.test:{first.port}')]
    assert second.requests == []


def test_a_hop_to_a_name_that_resolves_to_a_blocked_address_is_still_refused(servers):
    first, second = servers
    first.redirect_to = f'http://hop.example.test:{first.port}/final'
    names = Names(**{NAME: ['127.0.0.1'], 'hop.example.test': ['127.0.0.2']})
    with mock.patch('socket.getaddrinfo', names):
        with pytest.raises(Exception, match='blocked address'):
            send(f'http://{NAME}:{first.port}/start')
    assert second.requests == []


def test_the_next_address_is_tried_when_the_first_does_not_answer(servers):
    first, second = servers
    names = Names(**{NAME: [['127.0.0.3', '127.0.0.1'], '127.0.0.2']})
    with mock.patch('socket.getaddrinfo', names):
        assert send(f'http://{NAME}:{first.port}/hook', allow=('127.0.0.0/24',)) == 1
    assert len(first.requests) == 1 and second.requests == []


def test_a_proxy_looks_the_name_up_itself(servers):
    """With a proxy the connection goes to the proxy, which gets the name; nothing is pinned or sent to the checked address."""
    first, second = servers
    proxy = Recorder('127.0.0.4')
    try:
        names = Names(**{NAME: ['127.0.0.1', '127.0.0.2']})
        with (
            mock.patch('socket.getaddrinfo', names),
            mock.patch.dict(
                'os.environ', {'HTTP_PROXY': f'http://127.0.0.4:{proxy.port}', 'http_proxy': f'http://127.0.0.4:{proxy.port}', 'NO_PROXY': '', 'no_proxy': ''}
            ),
        ):
            assert send(f'http://{NAME}:{first.port}/hook') == 1
        assert proxy.requests == [(f'http://{NAME}:{first.port}/hook', f'{NAME}:{first.port}')]
        assert first.requests == [] and second.requests == []
    finally:
        proxy.close()


def make_certificate(directory, name):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = directory / f'{name}.crt', directory / f'{name}.key'
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(cert_file), str(key_file)


class TestTls:
    def test_the_certificate_is_checked_against_the_name_not_the_address(self, tmp_path, monkeypatch):
        cert, key = make_certificate(tmp_path, NAME)
        monkeypatch.setenv('REQUESTS_CA_BUNDLE', cert)
        server = Recorder('127.0.0.1', tls=(cert, key))
        try:
            with mock.patch('socket.getaddrinfo', Names(**{NAME: ['127.0.0.1', '127.0.0.2']})):
                assert send(f'https://{NAME}:{server.port}/hook') == 1
            assert server.requests == [('/hook', f'{NAME}:{server.port}')]
        finally:
            server.close()

    def test_a_certificate_of_another_name_is_refused(self, tmp_path, monkeypatch):
        cert, key = make_certificate(tmp_path, 'other.example.test')
        monkeypatch.setenv('REQUESTS_CA_BUNDLE', cert)
        server = Recorder('127.0.0.1', tls=(cert, key))
        try:
            with mock.patch('socket.getaddrinfo', Names(**{NAME: ['127.0.0.1', '127.0.0.2']})):
                with pytest.raises(Exception, match='Error sending webhook notification'):
                    send(f'https://{NAME}:{server.port}/hook')
            assert server.requests == []
        finally:
            server.close()


class TestDestination:
    def test_the_checked_addresses_are_kept(self):
        from awx.main.notifications.url_validation import check_destination

        names = Names(**{NAME: [['8.8.8.8', '8.8.4.4', '8.8.8.8']]})
        with mock.patch('socket.getaddrinfo', names), mock.patch('awx.main.notifications.url_validation.settings') as settings:
            settings.NOTIFICATION_IP_ALLOW_LIST = []
            destination = check_destination(f'https://{NAME}/x')
        assert destination.addresses == ('8.8.8.8', '8.8.4.4')

    def test_an_address_in_the_url_needs_no_pin(self):
        from awx.main.notifications.url_validation import check_destination

        with mock.patch('awx.main.notifications.url_validation.settings') as settings:
            settings.NOTIFICATION_IP_ALLOW_LIST = []
            assert check_destination('https://8.8.8.8/x').addresses == ()

    def test_pins_do_not_leak_out_of_the_block(self):
        from awx.main.notifications import url_validation

        url_validation_pins = url_validation._pinned
        with url_validation.pinned_to(url_validation.Destination('u', NAME, ('127.0.0.1',))):
            assert url_validation._key(NAME) in url_validation_pins.state['pins']
        assert not getattr(url_validation_pins, 'state', None)


class TestOneParser:
    @pytest.mark.parametrize(
        'url',
        [
            'http://127.0.0.1\\.good.example/',
            'http://good.example\\@127.0.0.1/',
            'http://127.0.0.1 .good.example/',
            'http://host\t.example/',
            'http://ex ample.org/',
        ],
    )
    def test_a_backslash_or_white_space_is_refused(self, servers, url):
        from awx.main.notifications.url_validation import SSRFBlockedError, check_destination

        with mock.patch('awx.main.notifications.url_validation.settings') as settings:
            settings.NOTIFICATION_IP_ALLOW_LIST = ['.good.example']
            with pytest.raises(SSRFBlockedError):
                check_destination(url)

    def test_a_space_in_the_path_or_query_is_still_sent_encoded(self, servers):
        first, _ = servers
        with mock.patch('socket.getaddrinfo', Names(**{NAME: ['127.0.0.1']})):
            send(f'http://{NAME}:{first.port}/my hook?a=b c')
        assert [path for path, host in first.requests] == ['/my%20hook?a=b%20c']

    def test_the_request_of_a_backslash_address_does_not_reach_the_server(self, servers):
        first, _ = servers
        with mock.patch('socket.getaddrinfo', Names()):
            with pytest.raises(Exception):
                send(f'http://127.0.0.1:{first.port}\\.good.example/hook', allow=('.good.example',))
        assert first.requests == []

    @pytest.mark.parametrize('url', ['http://exa_mple.org!/', 'http://a..b/', 'http://-bad.example/x'])
    def test_a_host_that_is_not_a_name_is_refused(self, url):
        from awx.main.notifications.url_validation import SSRFBlockedError, check_destination

        with pytest.raises(SSRFBlockedError):
            check_destination(url)

    def test_a_connection_to_a_host_that_was_not_checked_is_refused_while_pinned(self, servers):
        import requests

        from awx.main.notifications.url_validation import Destination, pinned_to

        first, _ = servers
        with pinned_to(Destination('http://other.example/', 'other.example', ('127.0.0.1',))):
            with pytest.raises(requests.exceptions.ConnectionError):
                requests.get(f'http://127.0.0.1:{first.port}/x', timeout=3)
        assert first.requests == []

    def test_the_host_itself_and_a_proxy_stay_allowed(self, servers):
        import requests

        from awx.main.notifications.url_validation import Destination, pinned_to

        first, _ = servers
        with pinned_to(Destination(f'http://127.0.0.1:{first.port}/x', '127.0.0.1', ())):
            assert requests.post(f'http://127.0.0.1:{first.port}/x', timeout=3).status_code == 200


class TestEmbeddedAddresses:
    @pytest.mark.parametrize(
        'ip',
        [
            '::ffff:10.0.0.1',
            '64:ff9b::a00:1',
            '64:ff9b::7f00:1',
            '2002:7f00:1::1',
            '2002:a9fe:a9fe::1',
            '::10.0.0.1',
            '64:ff9b:1::a00:1'.replace('a00:1', '0a:0001'),
        ],
    )
    def test_treated_like_the_ipv4_address_inside(self, ip):
        import ipaddress

        from awx.main.notifications.url_validation import _addresses_of

        assert any(a.version == 4 and not a.is_global for a in _addresses_of(ipaddress.ip_address(ip))), ip

    def test_blocked_and_allow_listed_like_the_ipv4_address(self):
        from awx.main.notifications.url_validation import SSRFBlockedError, check_destination

        def lookup(ip):
            return lambda host, port, *a, **k: [(socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, port, 0, 0))]

        for ip in ('64:ff9b::7f00:1', '2002:0a00:0001::1'):
            with mock.patch('socket.getaddrinfo', lookup(ip)), mock.patch('awx.main.notifications.url_validation.settings') as settings:
                settings.NOTIFICATION_IP_ALLOW_LIST = []
                with pytest.raises(SSRFBlockedError):
                    check_destination('http://x.example.org/')
        with mock.patch('socket.getaddrinfo', lookup('64:ff9b::a00:1')), mock.patch('awx.main.notifications.url_validation.settings') as settings:
            settings.NOTIFICATION_IP_ALLOW_LIST = ['10.0.0.0/8']
            assert check_destination('http://x.example.org/').addresses == ('64:ff9b::a00:1',)
        with mock.patch('socket.getaddrinfo', lookup('64:ff9b::a9fe:a9fe')), mock.patch('awx.main.notifications.url_validation.settings') as settings:
            settings.NOTIFICATION_IP_ALLOW_LIST = ['169.254.0.0/16']
            with pytest.raises(SSRFBlockedError):  # the link-local address is never allowed
                check_destination('http://x.example.org/')
