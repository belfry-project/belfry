"""Workload identity federation for the Microsoft Entra ID login: the client assertion.

Instead of a client secret, Belfry sends the projected Kubernetes service account token to the token endpoint as a
`client_assertion` (RFC 7523). The file path comes from Django settings only (never from the authenticator configuration), the
assertion goes only to the token endpoint of the configured Microsoft cloud, and the token itself is never logged or stored.
"""

import logging
import os
import stat
from urllib.parse import urlsplit

from django.conf import settings

from awx.external_auth import errors

logger = logging.getLogger('awx.external_auth.entra_id')

CLIENT_ASSERTION_TYPE = 'urn:ietf:params:oauth:client-assertion-type:jwt-bearer'
CREDENTIAL_CLIENT_SECRET = 'client_secret'
CREDENTIAL_FEDERATED = 'federated'


def token_file_path():
    return str(getattr(settings, 'ENTRA_FEDERATED_TOKEN_FILE', '') or '')


def read_assertion(backend):
    """Read the token file (it is rotated by Kubernetes, so it is read for every login). Returns the token as a string.

    Raises FederatedTokenUnavailable, with the reason in the server log (never the token), for a missing, unreadable,
    empty, oversized or malformed file.
    """
    path = token_file_path()
    limit = int(getattr(settings, 'ENTRA_FEDERATED_TOKEN_MAX_BYTES', 16384))
    reason = None
    token = ''
    if not path:
        reason = 'no token file is configured (setting ENTRA_FEDERATED_TOKEN_FILE / environment AZURE_FEDERATED_TOKEN_FILE)'
    else:
        try:
            # O_NONBLOCK so a named pipe cannot hang the login; only regular files are accepted
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    reason = 'the path is not a regular file'
                else:
                    raw = os.read(fd, limit + 1)
                    if len(raw) > limit:
                        reason = f'the file is larger than {limit} bytes'
                    else:
                        token = raw.decode('ascii', errors='replace').strip()
            finally:
                os.close(fd)
        except FileNotFoundError:
            reason = 'the file does not exist; is the projected service account token volume mounted in the web container?'
        except PermissionError:
            reason = 'the file cannot be read (permission denied)'
        except OSError as exc:
            reason = f'the file cannot be read ({exc.__class__.__name__})'
    if reason is None:
        if not token:
            reason = 'the file is empty'
        elif token.count('.') != 2 or any(c.isspace() for c in token):
            reason = 'the file does not contain a JWT'
    if reason is not None:
        logger.error('Federated login refused: service account token file %s unusable: %s', path or '(none)', reason)
        raise errors.FederatedTokenUnavailable(backend)
    return token


def check_destination(backend, url, authority, tenant):
    """The assertion may only go to the token endpoint of the configured Microsoft cloud and tenant."""
    parts = urlsplit(str(url or ''))
    expected = urlsplit(authority)
    allowed_scheme = parts.scheme == expected.scheme or (parts.scheme == 'http' and bool(getattr(settings, 'EXTERNAL_AUTH_ALLOW_INSECURE_HTTP', False)))
    ok = (
        allowed_scheme
        and parts.hostname == expected.hostname
        and parts.port in (None, expected.port)
        and parts.username is None
        and parts.path.startswith(f'/{tenant}/')
        and parts.path.rstrip('/').endswith('/token')
    )
    if not ok:
        logger.error(
            'Federated login refused: the token endpoint %s is not a token endpoint of %s/%s, the client assertion was not sent', url, authority, tenant
        )
        raise errors.ProviderMisconfigured(backend)
