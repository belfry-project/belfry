from types import SimpleNamespace

import pytest
from django.test import override_settings

from awx.main.utils.proxy import get_client_host, get_client_hosts


def request(**meta):
    return SimpleNamespace(META=meta)


@pytest.mark.parametrize(
    'hops, forwarded, expected',
    [
        (1, '10.9.9.9, 203.0.113.7', '203.0.113.7'),  # the client put 10.9.9.9 in front, the ingress appended the real address
        (2, '10.9.9.9, 203.0.113.7, 10.0.0.2', '203.0.113.7'),
        (1, '203.0.113.7', '203.0.113.7'),
        (3, '203.0.113.7', '203.0.113.7'),  # fewer entries than hops: the only one
    ],
)
def test_forwarded_for_uses_the_entry_added_by_the_proxy(hops, forwarded, expected):
    with override_settings(REMOTE_HOST_HEADERS=['HTTP_X_FORWARDED_FOR'], TRUSTED_PROXY_HOPS=hops):
        assert get_client_hosts(request(HTTP_X_FORWARDED_FOR=forwarded, REMOTE_ADDR='10.0.0.1')) == [expected]
        assert get_client_host(request(HTTP_X_FORWARDED_FOR=forwarded, REMOTE_ADDR='10.0.0.1')) == expected


def test_remote_addr_is_the_fallback():
    with override_settings(REMOTE_HOST_HEADERS=['HTTP_X_FORWARDED_FOR']):
        assert get_client_hosts(request(REMOTE_ADDR='10.0.0.1')) == ['10.0.0.1']


def test_other_headers_are_unchanged():
    with override_settings(REMOTE_HOST_HEADERS=['REMOTE_ADDR', 'REMOTE_HOST']):
        assert get_client_hosts(request(REMOTE_ADDR='10.0.0.1', REMOTE_HOST='h')) == ['10.0.0.1', 'h']
