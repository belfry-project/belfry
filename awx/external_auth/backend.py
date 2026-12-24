import functools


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
    from django.conf import settings

    from ansible_base.authentication.models import Authenticator

    def is_last_enabled(self):
        if not settings.DISABLE_LOCAL_AUTH:
            return False
        return bool(self.enabled and not type(self).objects.filter(enabled=True).exclude(id=self.id).exists())

    Authenticator.is_last_enabled = property(is_last_enabled)
