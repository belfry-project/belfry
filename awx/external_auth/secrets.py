"""Re-encryption of authenticator secrets when SECRET_KEY changes (used by regenerate_secret_key).

django-ansible-base derives its key from SECRET_KEY alone, so the AWX helpers (key from pk and field name) cannot be used.
The raw rows are read and written without model save/from_db, which would encrypt or decrypt with the current key.
"""

from django.test.utils import override_settings

from ansible_base.authentication.authenticator_plugins.utils import get_authenticator_plugin
from ansible_base.authentication.models import Authenticator, AuthenticatorUser
from ansible_base.lib.utils.encryption import Fernet256


def _fernet(secret_key):
    with override_settings(SECRET_KEY=secret_key):
        return Fernet256()


def reencrypt_authenticators(old_key, new_key, problems=None):
    """Re-encrypt the secrets of all login methods. Returns the names of the login methods that were skipped.

    A login method is skipped when its plugin can't be imported: without the plugin it is not known which fields hold a secret.
    A value that can't be read is added to `problems` as (type, id, field) when a list is given (the value is never shown); otherwise the error is raised.
    """
    old, new = _fernet(old_key), _fernet(new_key)
    skipped = []

    for pk, name, type_, configuration in list(Authenticator.objects.values_list('pk', 'name', 'type', 'configuration')):
        try:
            fields = get_authenticator_plugin(type_).configuration_encrypted_fields
        except ImportError:
            skipped.append(name)
            continue
        changed = False
        for field in fields:
            if configuration.get(field):
                try:
                    configuration[field] = new.encrypt_string(old.decrypt_string(configuration[field]))
                except Exception:
                    if problems is None:
                        raise
                    problems.append(('Authenticator', pk, field))
                    continue
                changed = True
        if changed:
            Authenticator.objects.filter(pk=pk).update(configuration=configuration)

    for pk, extra_data in list(AuthenticatorUser.objects.values_list('pk', 'extra_data')):
        if isinstance(extra_data, str) and old.is_encrypted_string(extra_data)[0]:
            try:
                value = new.encrypt_string(old.decrypt_string(extra_data))
            except Exception:
                if problems is None:
                    raise
                problems.append(('AuthenticatorUser', pk, 'extra_data'))
                continue
            AuthenticatorUser.objects.filter(pk=pk).update(extra_data=value)

    return skipped
