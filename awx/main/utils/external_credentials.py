"""Rules for the inputs that are sent to an external secret lookup (Vault, Azure Key Vault, ...).

Two rules, used by the credential test endpoint and by lookups during jobs:

* Stored secret inputs of a credential are only ever sent together with the stored connection inputs
  (``prepare_test_inputs``).
* The identity of the Belfry pod itself (service account token, managed identity) is only used for addresses that an
  administrator listed in ``CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST`` (``check_ambient_identity``).
"""

import os
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

import requests

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ParseError, PermissionDenied

__all__ = [
    'AmbientIdentityNotAllowed',
    'CredentialLookupError',
    'lookup_deadline',
    'lookup_time_limit',
    'guarded_lookup',
    'azure_authority',
    'normalize_azure_kv_plugin',
    'allowed_origins',
    'ambient_identity_description',
    'check_ambient_identity',
    'normalize_origin',
    'prepare_test_inputs',
]

# Metadata key that the test endpoint reads itself for credential types with a workload identity token.
RESERVED_METADATA_KEYS = ('job_template_id',)

_DEFAULT_PORTS = {'http': 80, 'https': 443}


class AmbientIdentityNotAllowed(Exception):
    """Raised before a lookup would send the identity of the Belfry pod to an address that is not allowed."""


def normalize_origin(value):
    """Return ``(scheme, host, port)`` of an http(s) URL, or None when the value is not a plain http(s) URL.

    Userinfo, backslashes, whitespace and control characters are refused: different URL parsers disagree on what the
    host is in such strings, and the host that is checked must be the host that is contacted.
    """
    if not isinstance(value, str) or not value:
        return None
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == '\\' for ch in value):
        return None
    try:
        parts = urlsplit(value)
        scheme = parts.scheme.lower()
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if scheme not in _DEFAULT_PORTS or not host or '@' in parts.netloc:
        return None
    return (scheme, host.lower().rstrip('.'), port if port is not None else _DEFAULT_PORTS[scheme])


def allowed_origins():
    origins = set()
    for entry in getattr(settings, 'CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST', None) or []:
        origin = normalize_origin(entry)
        if origin is not None:
            origins.add(origin)
    return origins


def _hashivault_ambient(kwargs):
    # Same order as awx_plugins.credentials.hashivault.handle_auth: the Kubernetes service account token is only read when
    # no token, user name and password or AppRole is given.
    if kwargs.get('token'):
        return None
    if kwargs.get('username') and kwargs.get('password'):
        return None
    if kwargs.get('role_id') and kwargs.get('secret_id'):
        return None
    if kwargs.get('kubernetes_role'):
        return _('the Kubernetes service account token of the Belfry pod')
    return None


def _azure_kv_ambient(kwargs):
    # awx_plugins.credentials.azure_kv falls back to the managed identity when tenant, client and secret are not all given.
    if kwargs.get('tenant') and kwargs.get('client') and kwargs.get('secret'):
        return None
    return _('the managed identity of the Belfry host')


# namespace of the credential type -> function(kwargs) returning a description of the ambient identity in use, or None
AMBIENT_IDENTITY_CHECKS = {
    'hashivault_kv': _hashivault_ambient,
    'hashivault_ssh': _hashivault_ambient,
    'hashivault-kv-oidc': _hashivault_ambient,
    'hashivault-ssh-oidc': _hashivault_ambient,
    'azure_kv': _azure_kv_ambient,
}


def ambient_identity_description(namespace, backend_kwargs):
    check = AMBIENT_IDENTITY_CHECKS.get(namespace)
    return check(backend_kwargs) if check else None


def check_ambient_identity(namespace, backend_kwargs):
    """Raise AmbientIdentityNotAllowed when the lookup would use the pod's own identity for an address that is not allowed."""
    what = ambient_identity_description(namespace, backend_kwargs)
    if what is None:
        return
    url = backend_kwargs.get('url')
    origin = normalize_origin(url)
    if origin is not None and origin in allowed_origins():
        return
    shown = '{}://{}:{}'.format(*origin) if origin is not None else _('an address that is not a plain http(s) URL')
    raise AmbientIdentityNotAllowed(
        _(
            'This lookup would authenticate with %(what)s at %(url)s. That is only allowed for addresses listed in the setting '
            'CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST (Settings, System). A system administrator can add %(url)s there, or the credential can '
            'use a token, user name and password or AppRole instead.'
        )
        % {'what': what, 'url': shown}
    )


def prepare_test_inputs(credential, request_inputs, request_metadata, can_change):
    """Build the keyword arguments for a test of an existing external credential.

    * Without permission to change the credential only the metadata fields of the plugin can differ from the stored data.
    * With permission to change it, secrets that were stored are only used while the connection inputs (every input that is
      not a secret, such as the URL) are the stored ones. When one of them is changed, every stored secret has to be entered again.
    * Metadata never overwrites an input field.
    """
    credential_type = credential.credential_type
    fields = {field['id']: field for field in credential_type.inputs.get('fields', [])}
    metadata_ids = {field['id'] for field in credential_type.inputs.get('metadata', [])}
    secret_ids = set(credential_type.secret_fields)
    internal_ids = {field_id for field_id, field in fields.items() if field.get('internal')}

    if not isinstance(request_inputs, dict) or not isinstance(request_metadata, dict):
        raise ParseError(_('The inputs and metadata must be objects.'))

    bad_metadata = sorted(str(key) for key in request_metadata if key in fields or (key not in metadata_ids and key not in RESERVED_METADATA_KEYS))
    if bad_metadata:
        raise ParseError(_('Unknown metadata field: %(names)s.') % {'names': ', '.join(bad_metadata)})

    changed = {}  # non-secret inputs that differ from the stored ones
    supplied_secrets = {}
    for name, value in request_inputs.items():
        if name not in fields or name in internal_ids:
            raise ParseError(_('Unknown input field: %(name)s.') % {'name': name})
        if name in secret_ids:
            if value != '$encrypted$':
                supplied_secrets[name] = value
        else:
            stored = credential.inputs.get(name, fields[name].get('default'))
            if (value or None) != (stored or None):
                changed[name] = value

    if (changed or supplied_secrets) and not can_change:
        raise PermissionDenied(_('Testing different inputs requires permission to change this credential. Only the metadata can be changed.'))

    backend_kwargs = {}
    for name in credential.inputs:
        if name in secret_ids and name not in internal_ids:
            continue
        backend_kwargs[name] = credential.inputs[name]
    backend_kwargs.update(changed)

    stored_secrets = [name for name in credential.inputs if name in secret_ids and name not in internal_ids and credential.inputs[name] not in ('', None)]
    if changed:
        missing = sorted(name for name in stored_secrets if name not in supplied_secrets)
        if missing:
            raise ParseError(
                _(
                    'The connection settings (%(changed)s) differ from the saved ones, so the saved secrets are not used. '
                    'Enter these secret fields again to test: %(missing)s.'
                )
                % {'changed': ', '.join(sorted(changed)), 'missing': ', '.join(missing)}
            )
    else:
        for name in stored_secrets:
            backend_kwargs[name] = credential.get_input(name)
    backend_kwargs.update(supplied_secrets)

    backend_kwargs.update(request_metadata)
    return backend_kwargs


_state = threading.local()
_original_rebuild_auth = requests.Session.rebuild_auth


def _rebuild_auth_same_origin_only(self, prepared_request, response):
    # requests calls this for every redirect it follows, after the new URL is set on prepared_request. It keeps the body of a 307/308
    # redirect and does not strip custom headers (such as X-Vault-Token), so a redirect to another origin would carry the secret along.
    if getattr(_state, 'active', False):
        new_origin = normalize_origin(prepared_request.url)
        old_origin = normalize_origin(response.request.url)
        if new_origin is None or new_origin != old_origin:
            raise requests.exceptions.RequestException(
                'The server answered with a redirect to another address. Lookups that use the identity of Belfry do not follow it.'
            )
    return _original_rebuild_auth(self, prepared_request, response)


def azure_authority(cloud_name):
    """The login address of an Azure cloud (the choices of the field "Cloud Environment"), or None for the public cloud and unknown names."""
    from awx_plugins.credentials import azure_kv

    if not cloud_name or cloud_name == azure_kv.default_cloud.name:
        return None
    for cloud in azure_kv.clouds:
        if cloud.name == cloud_name:
            return cloud.endpoints.active_directory
    return None


def normalize_azure_kv_plugin(plugin):
    """The plugin lists the clouds from a set: their order differs per process, and the first one is what an empty field means.
    The public cloud is first and the others are sorted."""
    for field in plugin.inputs.get('fields', []):
        if field.get('id') == 'cloud_name' and field.get('choices'):
            default = field.get('default')
            field['choices'] = sorted(field['choices'], key=lambda name: (name != default, name))


_original_initialize_credential = None


def _initialize_credential_for_cloud(tenant='', client='', secret=''):
    # The plugin builds its credential without the field "Cloud Environment", so it always logs in at the public cloud (or at the
    # address of the environment variable AZURE_AUTHORITY_HOST). The cloud of the lookup that runs in this thread is added here; other
    # threads and the process environment are not touched. A value of AZURE_AUTHORITY_HOST that an administrator set (also through
    # AWX_TASK_ENV) is kept.
    authority = getattr(_state, 'azure_authority', None)
    if authority and all((tenant, client, secret)) and not os.environ.get('AZURE_AUTHORITY_HOST'):
        from azure.identity import ClientSecretCredential

        return ClientSecretCredential(tenant_id=tenant, client_id=client, client_secret=secret, authority=authority)
    return _original_initialize_credential(tenant, client, secret)


def _install_azure_cloud_support():
    global _original_initialize_credential
    from awx_plugins.credentials import azure_kv

    if azure_kv._initialize_credential is not _initialize_credential_for_cloud:
        _original_initialize_credential = azure_kv._initialize_credential
        azure_kv._initialize_credential = _initialize_credential_for_cloud


@contextmanager
def guarded_lookup(namespace, backend_kwargs):
    """Wrap the call of a lookup backend.

    Refuses a lookup that would use the identity of the Belfry pod for an address that is not allowed, and while such a lookup runs
    no redirect to another origin is followed (the login request carries the service account token).
    For Azure Key Vault the cloud of the credential is used for the login, in this thread only.
    """
    check_ambient_identity(namespace, backend_kwargs)
    previous_authority = getattr(_state, 'azure_authority', None)
    if namespace == 'azure_kv':
        _install_azure_cloud_support()
        _state.azure_authority = azure_authority(backend_kwargs.get('cloud_name'))
    try:
        if ambient_identity_description(namespace, backend_kwargs) is None:
            yield
            return
        if requests.Session.rebuild_auth is not _rebuild_auth_same_origin_only:
            requests.Session.rebuild_auth = _rebuild_auth_same_origin_only
        previous = getattr(_state, 'active', False)
        _state.active = True
        try:
            yield
        finally:
            _state.active = previous
    finally:
        _state.azure_authority = previous_authority


class CredentialLookupError(Exception):
    """A lookup in an external vault failed. The text names the credential and the field and says why, without any secret value."""


def lookup_time_limit(maximum=None):
    """Seconds a lookup in an external vault may take (setting CREDENTIAL_LOOKUP_TIME_LIMIT, from 5 to 600, default 60)."""
    try:
        value = int(getattr(settings, 'CREDENTIAL_LOOKUP_TIME_LIMIT', 60))
    except (TypeError, ValueError):
        value = 60
    value = min(max(value, 5), 600)
    return min(value, maximum) if maximum else value


_original_send = requests.adapters.HTTPAdapter.send


def _seconds(value, left):
    """One value of a requests timeout, kept within the time that is left (None means: wait as long as allowed)."""
    return left if value is None or value <= 0 else min(float(value), left)


def _send_within_deadline(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
    # Every request of the lookup that runs in this thread goes through here, also those of retries of an SDK and of its login.
    deadline = getattr(_state, 'deadline', None)
    if deadline is not None:
        left = deadline - time.monotonic()
        if left <= 0:
            raise requests.exceptions.Timeout('The lookup took longer than the time limit of %d seconds.' % _state.limit)
        if isinstance(timeout, tuple):
            connect, read = (timeout + (None, None))[:2]
        elif timeout is None or isinstance(timeout, (int, float)):
            connect = read = timeout
        else:  # a urllib3 Timeout object
            connect, read = getattr(timeout, 'connect_timeout', None), getattr(timeout, 'read_timeout', None)
            connect = connect if isinstance(connect, (int, float)) else None
            read = read if isinstance(read, (int, float)) else None
        timeout = (_seconds(connect, left), _seconds(read, left))
    return _original_send(self, request, stream=stream, timeout=timeout, verify=verify, cert=cert, proxies=proxies)


if requests.adapters.HTTPAdapter.send is not _send_within_deadline:
    requests.adapters.HTTPAdapter.send = _send_within_deadline


@contextmanager
def lookup_deadline(seconds):
    """While it is active, every request that is sent by requests in this thread gets at most the time that is left (connect and
    read), and raises requests.exceptions.Timeout when nothing is left. Other threads and code outside the block are not affected."""
    previous = (getattr(_state, 'deadline', None), getattr(_state, 'limit', None))
    deadline = time.monotonic() + seconds
    if previous[0] is None or deadline < previous[0]:
        _state.deadline, _state.limit = deadline, seconds
    try:
        yield
    finally:
        _state.deadline, _state.limit = previous
