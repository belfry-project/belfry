"""A session made by an external login method lasts only as long as that method can be used.

The session remembers the login method it was made with (``SESSION_KEY``). On every request and every websocket message it
is checked that this method is still enabled and that the user is still linked to it. The check is one indexed query; its
result is kept for ``CHECK_SECONDS`` per session, and cleared at once in this process when a login method or a link changes,
so with several pods a change is seen everywhere within ``CHECK_SECONDS``.

A session of 1.4.2 does not say which method it was made with. It stays valid while the user is linked to at least one
enabled method and ends otherwise: such sessions are short (they end 30 minutes after the last request), and ending all of
them at the upgrade would sign out every user of a login method for no reason.
"""

import time

from django.contrib.auth import BACKEND_SESSION_KEY
from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_delete, post_save

SESSION_KEY = 'external_login_method'
EXTERNAL_BACKEND = 'ansible_base.authentication.backend.AnsibleBaseAuth'
# a new SSO session names the plugin of the login method as its backend until the library middleware rewrites it at the next request
PLUGIN_BACKEND_PREFIX = 'awx.external_auth.plugins.'
CHECK_SECONDS = 15
MAX_REMEMBERED = 2000

# (session key, user id, login method id) -> time until which the answer "valid" is trusted. Only valid answers are kept.
_checked = {}


def forget_checked(**kwargs):
    _checked.clear()


def _external_backend(session):
    backend = session.get(BACKEND_SESSION_KEY) or ''
    return backend == EXTERNAL_BACKEND or backend.startswith(PLUGIN_BACKEND_PREFIX)


def _is_external(session):
    return _external_backend(session) or session.get(SESSION_KEY) is not None


def _remember_login_method(sender, request, user, **kwargs):
    """Runs for every login: an SSO login records its method, any other login removes a record left by an earlier login."""
    session = getattr(request, 'session', None)
    if session is None:
        return
    link = getattr(user, 'social_user', None)
    provider_id = getattr(getattr(link, 'provider', None), 'pk', None)
    if provider_id is not None and _external_backend(session):
        session[SESSION_KEY] = provider_id
    else:
        session.pop(SESSION_KEY, None)


def _still_linked(user_id, method_id):
    from ansible_base.authentication.models import AuthenticatorUser

    links = AuthenticatorUser.objects.filter(user_id=user_id, provider__enabled=True)
    if method_id is not None:
        links = links.filter(provider__id=method_id)
    return links.exists()


def session_allowed(session, user):
    """Is this session still allowed to act as `user`? Sessions of local logins are always allowed (their own rules apply)."""
    if not _is_external(session):
        return True
    method_id = session.get(SESSION_KEY)
    key = (getattr(session, 'session_key', None), user.pk, method_id)
    now = time.monotonic()
    if key[0] is not None and _checked.get(key, 0) > now:
        return True
    if not _still_linked(user.pk, method_id):
        _checked.pop(key, None)
        return False
    if key[0] is not None:
        if len(_checked) >= MAX_REMEMBERED:
            for old in [k for k, until in list(_checked.items()) if until <= now]:
                _checked.pop(old, None)
            if len(_checked) >= MAX_REMEMBERED:
                _checked.clear()
        _checked[key] = now + CHECK_SECONDS
    return True


def session_allowed_cached(session, user):
    """True only when the answer "valid" is already known, without a query (for the websocket, which must not block)."""
    if not _is_external(session):
        return True
    key = (getattr(session, 'session_key', None), user.pk, session.get(SESSION_KEY))
    return key[0] is not None and _checked.get(key, 0) > time.monotonic()


def session_method_id(session):
    return session.get(SESSION_KEY)


def session_depends_on(session, user, method_id):
    """Would this session end, and leave the user without another way in, when login method `method_id` is switched off?

    A session that says which method it was made with depends on that one. A session of 1.4.2 does not say: it depends on the
    method when the user is linked to it and to no other enabled one.
    """
    from ansible_base.authentication.models import AuthenticatorUser

    if not _is_external(session):
        return False
    recorded = session.get(SESSION_KEY)
    if recorded is not None:
        return recorded == method_id and not other_way_in_exists(user, method_id)
    linked = AuthenticatorUser.objects.filter(user_id=user.pk, provider__id=method_id).exists()
    return linked and not other_way_in_exists(user, method_id)


def other_way_in_exists(user, method_id):
    """Is the user linked to an enabled login method other than `method_id`?"""
    from ansible_base.authentication.models import AuthenticatorUser

    return AuthenticatorUser.objects.filter(user_id=user.pk, provider__enabled=True).exclude(provider__id=method_id).exists()


def connect():
    from ansible_base.authentication.models import Authenticator, AuthenticatorUser

    user_logged_in.connect(_remember_login_method, dispatch_uid='external_auth_remember_login_method')
    post_save.connect(forget_checked, sender=Authenticator, dispatch_uid='external_auth_forget_checked_save')
    for model in (Authenticator, AuthenticatorUser):
        post_delete.connect(forget_checked, sender=model, dispatch_uid=f'external_auth_forget_checked_delete_{model.__name__}')
