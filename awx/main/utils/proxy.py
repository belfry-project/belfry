# Copyright (c) 2024 Ansible, Inc.
# All Rights Reserved.


# Django
from django.conf import settings

# DRF
from rest_framework.request import Request

# django-ansible-base
from ansible_base.lib.utils.requests import get_remote_hosts as dab_get_remote_hosts, split_header

"""
Note that these methods operate on request.environ. This data is from uwsgi.
It is the source data from which request.headers (read-only) is constructed.
"""


def is_proxy_in_headers(request: Request, proxy_list: list[str], headers: list[str]) -> bool:
    """
    Determine if the request went through at least one proxy in the list.
    Example:
    request.environ = {
        "HTTP_X_FOO": "8.8.8.8, 192.168.2.1",
        "REMOTE_ADDR": "192.168.2.1",
        "REMOTE_HOST": "foobar"
    }
    proxy_list = ["192.168.2.1"]
    headers = ["HTTP_X_FOO", "REMOTE_ADDR", "REMOTE_HOST"]

    The above would return True since 192.168.2.1 is a value for the header HTTP_X_FOO

    request: The DRF/Django request. request.environ dict will be used for searching for proxies
    proxy_list: A list of known and trusted proxies may be ip or hostnames
    headers: A list of keys for which to consider values that may contain a proxy
    """

    remote_hosts = set()

    for header in headers:
        for value in request.environ.get(header, '').split(','):
            value = value.strip()
            if value:
                remote_hosts.add(value)

    return bool(remote_hosts.intersection(set(proxy_list)))


def delete_headers_starting_with_http(request: Request, headers: list[str]):
    for header in headers:
        if header.startswith('HTTP_'):
            request.environ.pop(header, None)


FORWARDED_FOR = 'HTTP_X_FORWARDED_FOR'


def get_client_hosts(request, get_first_only: bool = False) -> list[str]:
    """Addresses of the client of a request, taken from the headers in REMOTE_HOST_HEADERS.

    A proxy appends the address of its peer to X-Forwarded-For, so a client can put anything in front of the value that the proxy
    added. Only the entry TRUSTED_PROXY_HOPS places from the right is used (default 1: the address the nearest proxy saw).
    When no header gives an address, REMOTE_ADDR is used. Requests from a trusted gateway (HTTP_X_TRUSTED_PROXY) are handled as before.
    """
    meta = getattr(request, 'META', None)
    if meta is None:
        return []
    if 'HTTP_X_TRUSTED_PROXY' in meta:
        return dab_get_remote_hosts(request, get_first_only=get_first_only)
    hops = max(int(getattr(settings, 'TRUSTED_PROXY_HOPS', 1)), 1)
    hosts = []
    for header in getattr(settings, 'REMOTE_HOST_HEADERS', ['REMOTE_ADDR', 'REMOTE_HOST']):
        values = split_header(meta.get(header, ''))
        if header == FORWARDED_FOR and values:
            values = [values[max(len(values) - hops, 0)]]
        hosts.extend(values)
    if not hosts and meta.get('REMOTE_ADDR'):
        hosts = [meta['REMOTE_ADDR']]
    return hosts[:1] if get_first_only else hosts


def get_client_host(request):
    hosts = get_client_hosts(request, get_first_only=True)
    return hosts[0] if hosts else None
