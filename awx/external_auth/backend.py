import functools
import logging

from django.conf import settings

logger = logging.getLogger('awx.external_auth.backend')


def only_social_logins():
    """Let the library backend answer only completed SSO logins.

    Django asks every backend for every password login. The library backend would then load all authenticators from the
    database (and fail with a server error if one cannot be decrypted), although a password can never log in through SSO.
    """
    from ansible_base.authentication.backend import AnsibleBaseAuth

    if getattr(AnsibleBaseAuth.authenticate, '_external_auth_guard', False):
        return
    original = AnsibleBaseAuth.authenticate

    @functools.wraps(original)
    def authenticate(self, request, *args, **kwargs):
        if 'response' not in kwargs or 'backend' not in kwargs:
            return None
        return original(self, request, *args, **kwargs)

    authenticate._external_auth_guard = True
    AnsibleBaseAuth.authenticate = authenticate


def allow_removing_last_authenticator():
    """The library refuses to disable or delete the last enabled authenticator, so an admin cannot be locked out.

    Belfry keeps local password login as the way in, so a broken or unwanted SSO authenticator may always be switched off.
    Only when local login is disabled (DISABLE_LOCAL_AUTH) the last enabled authenticator stays protected.
    """
    from ansible_base.authentication.models import Authenticator

    def is_last_enabled(self):
        if not settings.DISABLE_LOCAL_AUTH:
            return False
        return bool(self.enabled and not type(self).objects.filter(enabled=True).exclude(id=self.id).exists())

    Authenticator.is_last_enabled = property(is_last_enabled)


UNREADABLE_SECRET_ATTRIBUTE = 'unreadable_secret_fields'


def unreadable_secrets(authenticator):
    """Names of the secret settings of a login method that could not be decrypted (see keep_unreadable_secrets)."""
    return list(getattr(authenticator, UNREADABLE_SECRET_ATTRIBUTE, None) or [])


def keep_unreadable_secrets():
    """A login method whose secret can not be decrypted (database restored without its key, key changed) must not break anything else.

    The library raises while loading such a login method, so the login page, the list of login methods and logins through
    healthy login methods all failed with a server error, and the method could not even be switched off or deleted. Now the
    method loads with the stored (still encrypted) value in place and the names of the unreadable settings in
    `unreadable_secret_fields`. Because the value stays encrypted and is never replaced by an empty one:
     * saving the method for another reason (disable, rename) writes the same encrypted value back;
     * entering a new secret replaces it;
     * logging in through the method is refused (ExternalLoginMixin.setting), it never behaves as a method without a secret.
    """
    from cryptography.fernet import InvalidToken

    from ansible_base.authentication.authenticator_plugins.utils import get_authenticator_plugin
    from ansible_base.authentication.models import Authenticator
    from ansible_base.lib.utils.encryption import ansible_encryption

    if getattr(Authenticator.from_db.__func__, '_external_auth_guard', False):
        return

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super(Authenticator, cls).from_db(db, field_names, values)
        try:
            plugin = get_authenticator_plugin(instance.type)
        except ImportError:
            return instance  # logged by the library
        unreadable = []
        for field in getattr(plugin, 'configuration_encrypted_fields', []):
            if field in instance.configuration:
                value = instance.configuration[field]
                # Only a real token that can not be decrypted is unreadable. Anything else (plain text, a number, None) is handled by
                # the library exactly as before: plain text is used as it is, a value that is not a string raises as it always did.
                is_token = isinstance(value, str) and ansible_encryption.is_encrypted_string(value)[0]
                try:
                    instance.configuration[field] = ansible_encryption.decrypt_string(value)
                except (InvalidToken, ValueError) as exc:
                    if not is_token:
                        raise
                    logger.debug('Setting %s of login method %s: %s', field, instance.pk, type(exc).__name__)
                    unreadable.append(field)
        if unreadable:
            logger.warning(
                'The secret setting(s) %s of login method "%s" (id %s) can not be decrypted: the SECRET_KEY may have changed. '
                'Logging in through it is refused. Give it a new secret, switch it off or delete it.',
                ', '.join(unreadable),
                instance.name,
                instance.pk,
            )
        setattr(instance, UNREADABLE_SECRET_ATTRIBUTE, unreadable)
        return instance

    from_db.__func__._external_auth_guard = True
    Authenticator.from_db = from_db
