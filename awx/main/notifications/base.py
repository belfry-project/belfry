# Copyright (c) 2016 Ansible, Inc.
# All Rights Reserved.

import socket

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


def describe_request_error(exc):
    """Short readable text for an error of the requests library. The text of these errors holds the
    full URL, and in a webhook URL the path is often a secret, so the original text is never used."""
    if isinstance(exc, (ConnectTimeout, ReadTimeout, Timeout, socket.timeout)):
        return 'the destination did not answer in time'
    if isinstance(exc, SSLError):
        return 'the TLS connection to the destination failed'
    if isinstance(exc, RequestException):
        return 'the connection to the destination failed ({})'.format(type(exc).__name__)
    return type(exc).__name__


class AWXBaseEmailBackend(BaseEmailBackend):
    def format_body(self, body):
        return body
