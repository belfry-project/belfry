import contextlib
import ipaddress
import logging
import re
import socket
import threading
from typing import NamedTuple

from django.conf import settings
import requests.utils
from urllib3.exceptions import LocationParseError
from urllib3.util import connection as urllib3_connection
from urllib3.util import parse_url

logger = logging.getLogger('awx.main.notifications.url_validation')

# Link-local addresses are always blocked regardless of allowlist settings.
# Protects cloud metadata endpoints (169.254.169.254) even if DNS is subverted
# for an allowlisted hostname.
_DENY_NETWORKS = (
    ipaddress.ip_network('169.254.0.0/16'),
    ipaddress.ip_network('fe80::/10'),
)


class SSRFBlockedError(Exception):
    pass


_NAT64 = ipaddress.ip_network('64:ff9b::/96')
_NAT64_LOCAL = ipaddress.ip_network('64:ff9b:1::/48')
_SIX_TO_FOUR = ipaddress.ip_network('2002::/16')
_TEREDO = ipaddress.ip_network('2001::/32')
_V4_COMPATIBLE = ipaddress.ip_network('::/96')


def _addresses_of(ip):
    """The address itself and every IPv4 address that is inside it (mapped, compatible, NAT64, 6to4, Teredo): all of them count."""
    found = [ip]
    if ip.version == 6:
        embedded = []
        if ip.ipv4_mapped is not None:
            embedded.append(ip.ipv4_mapped)
        if ip in _NAT64 or ip in _V4_COMPATIBLE:
            embedded.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
        if ip in _NAT64_LOCAL:
            embedded.append(ipaddress.IPv4Address(ip.packed[6:8] + ip.packed[9:11]))  # RFC 6052, prefix length 48
        if ip in _SIX_TO_FOUR:
            embedded.append(ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF))
        if ip in _TEREDO:
            embedded.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF ^ 0xFFFFFFFF))  # the client address, inverted
            embedded.append(ipaddress.IPv4Address((int(ip) >> 64) & 0xFFFFFFFF))  # the server address
        found.extend(embedded)
    return found


def _is_always_denied(ip):
    for check_ip in _addresses_of(ip):
        for net in _DENY_NETWORKS:
            if check_ip.version == net.version and check_ip in net:
                return True
    return False


def _is_ip_allowed(ip, allow_list):
    for entry in allow_list:
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if ip.version == network.version and ip in network:
            return True
    return False


def _is_hostname_allowed(hostname, allow_list):
    hostname = hostname.lower()
    for entry in allow_list:
        try:
            ipaddress.ip_network(entry, strict=False)
            continue
        except ValueError:
            pass
        entry = entry.lower()
        if hostname == entry:
            return True
        # ".example.com" matches "foo.example.com" but not "example.com"
        if entry.startswith('.') and hostname.endswith(entry):
            return True
    return False


class Destination(NamedTuple):
    """A notification URL that passed the check, with the addresses the check saw (empty when there is nothing to pin)."""

    url: str
    hostname: str
    addresses: tuple


_HOST = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9_]([A-Za-z0-9_-]{0,62}[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]{0,62}[A-Za-z0-9_])?)*\.?$')


def _split(url):
    """The host and port of a URL as the connection of `requests` (urllib3) reads them. One parser for the check and the request."""
    if not isinstance(url, str) or re.search(r'[^\S ]|[\\\x00-\x1f\x7f]', url.strip()):
        raise SSRFBlockedError('Notification URL has a backslash, a tab, a line break or a control character')
    try:
        parts = parse_url(url.strip())
    except LocationParseError:
        raise SSRFBlockedError('Notification URL can not be read')
    # a space in the path or query is encoded by the request, a space in the host is refused below
    host = (parts.host or '').strip('[]')
    if not host or not parts.scheme:
        raise SSRFBlockedError(f"Notification URL has no hostname: {url}")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        ascii_host = host
        try:
            ascii_host = host.encode('idna').decode('ascii')
        except UnicodeError:
            pass
        if not _HOST.match(ascii_host):
            raise SSRFBlockedError('Notification URL host is not a host name or an address')
        host = ascii_host
    return host, parts.port


def check_destination(url):
    """Resolve the URL's hostname and reject private, loopback, and link-local addresses
    unless the resolved IP or hostname is in NOTIFICATION_IP_ALLOW_LIST.
    Link-local addresses (169.254.0.0/16, fe80::/10) are always blocked. An address with an IPv4 address inside (mapped, NAT64,
    6to4, Teredo) is checked as that IPv4 address too.

    Returns a Destination. Send the request inside `pinned_to(destination)`, so the connection uses the addresses that were
    checked here and not the answer of a second name lookup.
    """
    hostname, port = _split(url)

    allow_list = getattr(settings, 'NOTIFICATION_IP_ALLOW_LIST', [])
    hostname_allowed = _is_hostname_allowed(hostname, allow_list)

    try:
        addrinfo = socket.getaddrinfo(hostname, port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        if hostname_allowed:
            return Destination(url, hostname, ())
        raise SSRFBlockedError(f"Cannot resolve notification URL hostname {hostname!r}: {e}")

    addresses = []
    for family, _, _, _, sockaddr in addrinfo:
        ip = ipaddress.ip_address(sockaddr[0])
        if _is_always_denied(ip):
            raise SSRFBlockedError(f"Notification URL {hostname!r} resolves to link-local address {ip} (always blocked)")
        if not hostname_allowed:
            for check_ip in _addresses_of(ip):
                # Everything that is not a public address: private, loopback, reserved, shared address space (100.64.0.0/10), multicast
                if not check_ip.is_global or check_ip.is_multicast:
                    if not _is_ip_allowed(check_ip, allow_list):
                        raise SSRFBlockedError(f"Notification URL {hostname!r} resolves to blocked address {ip}")
        if sockaddr[0] not in addresses:
            addresses.append(sockaddr[0])

    try:
        ipaddress.ip_address(hostname)
        addresses = []  # an address needs no lookup
    except ValueError:
        pass
    return Destination(url, hostname, tuple(addresses))


def validate_url(url):
    """The check of `check_destination`, for callers that only need the answer. Returns the URL."""
    return check_destination(url).url


# --- connecting to what was checked -------------------------------------------------------------------------------------------
#
# The connection of the `requests` library looks the name up again. A name that answers with an allowed address to the check and with
# another (internal) address a moment later would get past the check. Inside `pinned_to` the connection of this thread uses the checked
# addresses for that name. Only the way to the address changes: the URL, the Host header, the TLS server name and the certificate check
# keep using the name. Every redirect hop is checked and pinned on its own.
#
# With a proxy (HTTP_PROXY, HTTPS_PROXY and NO_PROXY of the environment), the connection goes to the proxy and the proxy looks the name
# up and connects. That lookup can not be pinned from here, so the check above is the only check: it uses this server's name lookup, and
# the allow list is applied to that answer. Whoever sets a proxy owns the decision where it may connect; limit it at the proxy.

_pinned = threading.local()
# a reloaded module must not wrap its own wrapper
_original_create_connection = getattr(urllib3_connection.create_connection, 'original', urllib3_connection.create_connection)


def _key(hostname):
    host = hostname.strip('[]').rstrip('.')
    try:
        return host.encode('idna').decode('ascii').lower()
    except UnicodeError:
        return host.lower()


def _create_connection(address, *args, **kwargs):
    state = getattr(_pinned, 'state', None)
    if state:
        key = _key(address[0])
        addresses = state['pins'].get(key)
        if addresses:
            error = None
            for ip in addresses:
                try:
                    return _original_create_connection((ip, address[1]), *args, **kwargs)
                except OSError as e:
                    error = e
            raise error
        if key not in state['free']:
            # the host that is connected to is not the one that was checked (another parser, a redirect, ...)
            raise OSError('Connection refused by Belfry: the address was not checked')
    return _original_create_connection(address, *args, **kwargs)


_create_connection.original = _original_create_connection
urllib3_connection.create_connection = _create_connection


def _proxy_hosts(url):
    hosts = set()
    try:
        proxies = requests.utils.get_environ_proxies(url)
    except Exception:
        return hosts
    for proxy in proxies.values():
        try:
            host = parse_url(proxy).host
        except LocationParseError:
            continue
        if host:
            hosts.add(_key(host))
    return hosts


@contextlib.contextmanager
def pinned_to(destination):
    """Connections made by this thread go to the addresses checked for the name of `destination`, and to nothing else.

    Without checked addresses (an IP address in the URL, or an allow-listed name that did not resolve) that host itself may be
    connected to. A proxy of the environment may be connected to as well: it looks the name up itself.
    """
    previous = getattr(_pinned, 'state', None)
    key = _key(destination.hostname)
    state = {'pins': {}, 'free': set(_proxy_hosts(destination.url))}
    if destination.addresses:
        state['pins'][key] = destination.addresses
    else:
        state['free'].add(key)
    _pinned.state = state
    try:
        yield
    finally:
        _pinned.state = previous


def get_hostname(url):
    return parse_url(url).host
