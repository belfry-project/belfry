import socket
import ssl
import threading
from types import SimpleNamespace

from awx.main.notifications.irc_backend import IrcBackend
from awx.main.tests.functional.external_auth.fake_saml_idp import make_key_and_cert


class TlsIrcServer:
    """Just enough of an IRC server over TLS: welcomes the client, then records the private messages it sends."""

    def __init__(self, tmp_path):
        key, cert = make_key_and_cert('irc.example.org')
        (tmp_path / 'key.pem').write_bytes(key)
        (tmp_path / 'cert.pem').write_text(cert)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(str(tmp_path / 'cert.pem'), str(tmp_path / 'key.pem'))
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(1)
        self.listener.settimeout(20)
        self.port = self.listener.getsockname()[1]
        self.received = []
        self.error = None
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        try:
            conn, _ = self.listener.accept()
            conn.settimeout(20)
            with self.context.wrap_socket(conn, server_side=True) as tls:
                buffer = b''
                welcomed = False
                while True:
                    data = tls.recv(4096)
                    if not data:
                        return
                    buffer += data
                    while b'\r\n' in buffer:
                        line, buffer = buffer.split(b'\r\n', 1)
                        self.received.append(line.decode())
                        if line.startswith(b'USER') and not welcomed:
                            welcomed = True
                            tls.sendall(b':irc.example.org 001 belfry :Welcome\r\n')
        except Exception as e:  # reported by the test through .error
            self.error = e
        finally:
            self.listener.close()


def test_irc_over_ssl_delivers_the_message(tmp_path):
    server = TlsIrcServer(tmp_path)
    backend = IrcBackend('127.0.0.1', server.port, 'belfry', '', True)
    message = SimpleNamespace(subject='job 5 succeeded', recipients=lambda: ['someone'])

    sent = backend.send_messages([message])

    server.thread.join(10)
    assert server.error is None
    assert sent == 1
    assert 'PRIVMSG someone :job 5 succeeded' in server.received
