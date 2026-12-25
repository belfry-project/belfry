"""Replacement for the social-auth pipeline of ansible_base.authentication.

It differs from the library pipeline on purpose:
 * accounts are found only by (authenticator, uid); the currently logged in user is never used as a target
 * a new user is created, never matched to an existing user by email (see linking.py)
 * the library step that treats a username like a uid (and can crash on SYSTEM_USERNAME = None) is not used
 * tokens are not stored in the link record
"""

import logging

from django.contrib.auth import get_user_model
from django.db import transaction

from ansible_base.authentication.social_auth import SOCIAL_AUTH_PIPELINE_FAILED_STATUS, create_user_claims_pipeline

from awx.external_auth import audit, errors, linking
from awx.external_auth.reconcile import FAILURE_ATTRIBUTE

logger = logging.getLogger('awx.external_auth.pipeline')


def check_authenticator_enabled(backend, *args, **kwargs):
    instance = getattr(backend, 'database_instance', None)
    if instance is None or not instance.enabled:
        raise errors.AuthenticatorDisabled(backend)


def check_login_claims(backend, uid, *args, **kwargs):
    """Plugin specific checks of the validated token (tenant, groups overage, ...). May raise ExternalLoginError."""
    if not isinstance(uid, str) or not uid or len(uid) > 255:
        raise errors.InvalidIdentityToken(backend)
    backend.check_login_claims()


def lookup_link(backend, uid, *args, **kwargs):
    """Find the existing link. The user that is already logged in (kwargs['user']) is deliberately ignored."""
    social = backend.strategy.storage.user.get_social_auth(backend.name, uid)
    if social is not None:
        recorded = (social.extra_data or {}).get('iss')
        current = backend.identity_issuer()
        if recorded and current and recorded != current:
            raise errors.IdentityChanged(backend)
    return {'social': social, 'user': social.user if social else None, 'is_new': social is None, 'new_association': social is None}


def resolve_user(backend, uid, details, user=None, *args, **kwargs):
    if user is not None:
        if not user.is_active:
            raise errors.InactiveUser(backend)
        return {'is_new': False}
    try:
        new_user, created = linking.find_or_create_user(
            authenticator=backend.database_instance,
            uid=uid,
            details=details,
            link_existing=bool(backend.setting('LINK_EXISTING_USERS', False)) and backend.can_link_existing(),
            email_trusted=backend.email_trusted(),
        )
    except Exception as exc:
        logger.exception('Could not create a user for an external login')
        raise errors.AccountConflict(backend) from exc
    if not created:
        audit.record_linked_existing_user(new_user, backend.database_instance, uid)
    return {'user': new_user, 'is_new': created, 'created_by_login': created}


def sync_profile(backend, details, user=None, *args, **kwargs):
    """The identity provider is the source of truth for names and email; the username never changes after creation."""
    if user is None:
        return
    changed = []
    for field in ('first_name', 'last_name', 'email'):
        value = details.get(field)
        if isinstance(value, str) and value and getattr(user, field) != value[: 150 if field != 'email' else 254]:
            setattr(user, field, value[: 150 if field != 'email' else 254])
            changed.append(field)
    if changed:
        user.save(update_fields=changed)


def apply_maps(backend, *args, **kwargs):
    """Group/attribute maps (allow, superuser, organization, team, role). Undo a user created by a login that is denied."""
    _warn_if_groups_claim_missing(backend, kwargs.get('response'))
    try:
        _enforce_allow_maps(backend, kwargs.get('response'), kwargs.get('user'))
        result = create_user_claims_pipeline(*args, backend=backend, **kwargs)
    except Exception:
        _discard_new_user(kwargs)
        raise
    user = kwargs.get('user')
    if user is not None and getattr(user, FAILURE_ATTRIBUTE, None) is not None:
        _discard_new_user(kwargs)
        raise errors.RolesNotApplied(backend)
    if result == SOCIAL_AUTH_PIPELINE_FAILED_STATUS:
        _discard_new_user(kwargs)
        raise errors.AccessDenied(backend)


def _enforce_allow_maps(backend, response, user):
    """Settle what the library leaves open when a map has ``revoke`` off.

    * A login method with enabled ``allow`` maps refuses a user when none of them produced a result for this login. The library
      treats a trigger that does not match as "skipped" unless ``revoke`` is on, and a skipped ``allow`` map lets the user in.
    * A login method with enabled ``is_superuser`` maps takes the flag away from a user for whom none of them applies.
    """
    from ansible_base.authentication.models import AuthenticatorMap
    from ansible_base.authentication.utils.claims import create_claims, merge_groups_from_claim_sources

    auth = backend.database_instance
    maps = list(AuthenticatorMap.objects.filter(authenticator=auth.pk, enabled=True))
    allow_ids = {str(m.pk) for m in maps if m.map_type == 'allow'}
    has_superuser_map = any(m.map_type == 'is_superuser' for m in maps)
    if (not allow_ids and not has_superuser_map) or user is None:
        return
    groups_claim = backend.groups_claim if backend.groups_claim is not None else 'Group'
    id_token = backend.id_token if hasattr(backend, 'id_token') else None
    groups = backend.get_user_groups(merge_groups_from_claim_sources(groups_claim, response, id_token))
    result = create_claims(auth, user.username, backend.get_claims_attrs(response), groups)
    if has_superuser_map and result['is_superuser'] is None and user.is_superuser:
        user.is_superuser = False
        user.save(update_fields=['is_superuser'])
    if not allow_ids:
        return
    # a real result is a boolean; 'skipped' and 'invalid' (unknown trigger keys) are not results
    touched = any(
        str(key) in allow_ids and isinstance(value, bool) for entry in result['last_login_map_results'] for key, value in entry.items() if key != 'enabled'
    )
    if not touched:
        raise errors.AccessDenied(backend)


def _warn_if_groups_claim_missing(backend, response):
    """Group maps with a token that has no groups claim at all: the most likely configuration mistake, so name the claim."""
    claim = backend.groups_claim
    if claim in backend.all_claims(response):
        return
    uses_groups = any('groups' in (triggers or {}) for triggers in backend.database_instance.authenticator_maps.values_list('triggers', flat=True))
    if uses_groups:
        logger.warning(
            'Authenticator %s has maps with a group trigger, but the login has no "%s" claim at all, so no group matches. '
            'Check the groups claim name (GROUPS_CLAIM) and the claims configured at the identity provider.',
            backend.database_instance.name,
            claim,
        )


def _discard_new_user(kwargs):
    user = kwargs.get('user')
    if user is not None and kwargs.get('created_by_login'):
        with transaction.atomic():
            get_user_model().objects.filter(pk=user.pk).delete()
