"""Account linking and user creation for external logins (shared by OIDC and, later, SAML).

Rules (see the design notes):
 * A login is identified only by (authenticator, uid), where the uid comes from a validated token or assertion.
   Username and email are never used to find an account that is already linked.
 * By default a first login always creates a new user. If the wanted username is taken, a suffix is added.
 * Opt-in per authenticator (LINK_EXISTING_USERS): a first login may take over one existing user by username (ignoring the case of the letters A to Z) or
   email, but only if that user has no usable password, is not a superuser or system auditor, has no other link to an
   authenticator, is active, and the match is unique. Email matches also need a verified email.
 * A login never takes over an account that has a local password.
"""

import hashlib
import logging
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from ansible_base.authentication.models import AuthenticatorUser

logger = logging.getLogger('awx.external_auth.linking')

USERNAME_MAX_LENGTH = 150
_INVALID_USERNAME_CHARS = re.compile(r'[^\w.@+-]', re.UNICODE)


def clean_username(value):
    """Make a provider supplied name usable as a Django username. Returns '' if nothing is left."""
    if not isinstance(value, str):
        return ''
    value = _INVALID_USERNAME_CHARS.sub('_', value.strip())
    return value[:120]


def is_system_username(name):
    system_username = getattr(settings, 'SYSTEM_USERNAME', None)
    return bool(system_username) and name.casefold() == str(system_username).casefold()


def username_taken(username):
    return get_user_model().objects.filter(username__iexact=username).exists()


def free_username(wanted, authenticator_slug, uid):
    """Return `wanted` if no user has that name (ignoring case), else the name with a stable suffix."""
    if wanted and not username_taken(wanted) and not is_system_username(wanted):
        return wanted
    base = wanted or 'user'
    digest = hashlib.sha256(f'{authenticator_slug}\0{uid}'.encode()).hexdigest()
    for length in (6, 8, 12, 16, 24):
        candidate = f'{base[:100]}-{digest[:length]}'
        if not username_taken(candidate):
            return candidate
    raise IntegrityError('no free username')


def has_local_password(user):
    """True if the user can log in with a password. Users without one (unusable or blank) can only come from SSO."""
    return bool(user.password) and user.has_usable_password()


def _is_system_auditor(user):
    try:
        return bool(user.is_system_auditor)
    except Exception:  # property touches RBAC tables; treat failure as "yes" to stay on the safe side
        return True


def _ascii_lower(value):
    """Lower case for the letters A to Z only (str.lower() also changes letters such as the Kelvin sign into ASCII letters)."""
    return ''.join(chr(ord(c) + 32) if 'A' <= c <= 'Z' else c for c in value)


def linkable_user(username, email, email_trusted):
    """Return the one existing user the login may take over, or None. Never raises on ambiguity."""
    User = get_user_model()
    found = {}
    if username:
        # The database compares with UPPER(), which makes some other letters equal to ASCII ones (dotless i, long s, Kelvin sign):
        # it only narrows down, a user name matches when it is equal after lowering A to Z.
        wanted = _ascii_lower(username)
        for user in User.objects.filter(username__iexact=username)[:20]:
            if _ascii_lower(user.username) == wanted:
                found[user.pk] = user
    if email and email_trusted:
        for user in User.objects.filter(email__iexact=email)[:20]:
            found[user.pk] = user
    candidates = list(found.values())
    if len(candidates) != 1:
        if len(candidates) > 1:
            logger.warning('External login not linked: more than one existing user matches')
        return None
    user = candidates[0]
    reasons = []
    if not user.is_active:
        reasons.append('inactive')
    if user.is_superuser or _is_system_auditor(user):
        reasons.append('privileged')
    if has_local_password(user):
        reasons.append('has a local password')
    if AuthenticatorUser.objects.filter(user=user).exists():
        reasons.append('already linked')
    if reasons:
        logger.warning('External login not linked to existing user %s: %s', user.pk, ', '.join(reasons))
        return None
    return user


def find_or_create_user(*, authenticator, uid, details, link_existing, email_trusted):
    """Return (user, created). Called only when (authenticator, uid) has no link yet."""
    User = get_user_model()
    wanted = clean_username(details.get('username')) or clean_username((details.get('email') or '').split('@')[0]) or clean_username(uid)
    email = (details.get('email') or '').strip()
    if email and not isinstance(details.get('email'), str):
        email = ''
    email_verified = details.get('email_verified')
    can_match_email = bool(email) and (email_trusted or email_verified is True) and email_verified is not False

    if link_existing:
        existing = linkable_user(wanted, email, can_match_email)
        if existing is not None:
            return existing, False

    for _attempt in range(3):
        username = free_username(wanted, authenticator.slug, uid)
        try:
            with transaction.atomic():
                user = User(
                    username=username,
                    email=email[:254],
                    first_name=(details.get('first_name') or '')[:150],
                    last_name=(details.get('last_name') or '')[:150],
                )
                user.set_unusable_password()
                user.save()
            return user, True
        except IntegrityError:
            continue
    raise IntegrityError('could not create user')
