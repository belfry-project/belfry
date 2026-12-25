"""Rules for the inputs that are sent to an external secret lookup (Vault, Azure Key Vault, ...).

Two rules, used by the credential test endpoint and by lookups during jobs:

* Stored secret inputs of a credential are only ever sent together with the stored connection inputs
  (``prepare_test_inputs``).
* The identity of the Belfry pod itself (service account token, managed identity) is only used for addresses that an
  administrator listed in ``CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST`` (``check_ambient_identity``).
"""

import threading
from contextlib import contextmanager
from urllib.parse import urlsplit

import requests

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ParseError, PermissionDenied

__all__ = [
    'AmbientIdentityNotAllowed',
    'guarded_lookup',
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


@contextmanager
def guarded_lookup(namespace, backend_kwargs):
    """Wrap the call of a lookup backend.

    Refuses a lookup that would use the identity of the Belfry pod for an address that is not allowed, and while such a lookup runs
    no redirect to another origin is followed (the login request carries the service account token).
    """
    check_ambient_identity(namespace, backend_kwargs)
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
