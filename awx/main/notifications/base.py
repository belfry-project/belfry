# Copyright (c) 2016 Ansible, Inc.
# All Rights Reserved.

import os
import socket
import ssl

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from requests.exceptions import ConnectTimeout, ReadTimeout, RequestException, SSLError, Timeout

DEFAULT_SEND_TIMEOUT = 30
MAX_CONNECT_TIMEOUT = 10


def send_timeout():
    """Seconds a notification may wait for a destination to connect and to answer (setting NOTIFICATION_SEND_TIMEOUT)."""
    try:
        value = float(getattr(settings, 'NOTIFICATION_SEND_TIMEOUT', DEFAULT_SEND_TIMEOUT))
    except (TypeError, ValueError):
        return DEFAULT_SEND_TIMEOUT
    return value if value > 0 else DEFAULT_SEND_TIMEOUT


def request_timeout(remaining=None):
    """Value for the timeout argument of requests: (connect, read). Every wait stays within `remaining` seconds,
    by default within the whole NOTIFICATION_SEND_TIMEOUT."""
    total = send_timeout() if remaining is None else max(remaining, 0.1)
    return (min(total, MAX_CONNECT_TIMEOUT), total)


def _error_reason(exc):
    """The reason below an error of the requests library, only from sources that never hold the URL: the verify
    message of OpenSSL, a failed name lookup, or the text of a system error number. Empty when there is none."""
    seen, todo = set(), [exc]
    while todo:
        e = todo.pop(0)
        if not isinstance(e, BaseException) or id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, ssl.SSLCertVerificationError):
            return 'certificate verify failed: {}'.format(e.verify_message)
        if isinstance(e, socket.gaierror):
            return 'the host name could not be resolved'
        if isinstance(e, OSError) and not isinstance(e, (RequestException, ssl.SSLError)) and isinstance(e.errno, int):
            return os.strerror(e.errno)
        todo.extend([getattr(e, 'reason', None), e.__cause__, e.__context__, *e.args])
    return ''


def describe_request_error(exc):
    """Short readable text for an error of the requests library. The text of these errors holds the
    full URL, and in a webhook URL the path is often a secret, so the original text is never used."""
    if isinstance(exc, (ConnectTimeout, ReadTimeout, Timeout, socket.timeout)):
        return 'the destination did not answer in time'
    if isinstance(exc, SSLError):
        reason = _error_reason(exc)
        return 'the TLS connection to the destination failed' + (' ({})'.format(reason) if reason else '')
    if isinstance(exc, RequestException):
        return 'the connection to the destination failed ({})'.format(_error_reason(exc) or type(exc).__name__)
    return type(exc).__name__


class AWXBaseEmailBackend(BaseEmailBackend):
    def format_body(self, body):
        return body
