"""The text of a failed send names the reason, and never the URL: its path is often a secret."""

import datetime
import socket
import ssl
import threading

import pytest
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from awx.main.notifications.base import describe_request_error

SECRET = 'T000-secret-path'


def _error(url, verify=True):
    with pytest.raises(requests.exceptions.RequestException) as e:
        requests.post(url, json={}, timeout=5, verify=verify)
    text = describe_request_error(e.value)
    assert SECRET in str(e.value) or 'Timeout' in type(e.value).__name__  # the original text is the one that leaks
    assert SECRET not in text
    return text


def _write_certificate(path):
    """A self-signed certificate for localhost, with its key."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), False)
        .sign(key, hashes.SHA256())
    )
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        + cert.public_bytes(serialization.Encoding.PEM)
    )
    return path


def test_certificate_reason(tmp_path):
    pem = _write_certificate(tmp_path / 'server.pem')
    trusted = _write_certificate(tmp_path / 'other.pem')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    server = socket.create_server(('127.0.0.1', 0))

    def serve():
        try:
            conn, _addr = server.accept()
            context.wrap_socket(conn, server_side=True)
        except OSError:
            pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        text = _error(f'https://localhost:{server.getsockname()[1]}/{SECRET}', verify=str(trusted))
    finally:
        server.close()
        thread.join(5)
    assert text.startswith('the TLS connection to the destination failed (certificate verify failed: self')


def test_refused_connection():
    with socket.create_server(('127.0.0.1', 0)) as s:
        port = s.getsockname()[1]
    assert _error(f'http://127.0.0.1:{port}/{SECRET}') == 'the connection to the destination failed (Connection refused)'


def test_unknown_host():
    assert _error(f'http://no-such-host.invalid/{SECRET}') == 'the connection to the destination failed (the host name could not be resolved)'
