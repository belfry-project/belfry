"""Activity stream entries for login method changes, without secrets.

Authenticators and maps are not models the activity stream knows (it has a link field per model, and adding one needs a
migration of the main app), so the entries carry object1 = 'authenticator' / 'authenticator_map' and the changes as JSON
and are not linked to a row. They are visible to superusers and system auditors, like other entries of deleted objects.
"""

import json
import logging

from crum import get_current_user
from django.conf import settings
from django.db.models.signals import post_delete, post_save, pre_save

from ansible_base.authentication.authenticator_plugins.utils import get_authenticator_plugin
from ansible_base.authentication.models import Authenticator, AuthenticatorMap
from ansible_base.lib.utils.encryption import ansible_encryption

logger = logging.getLogger('awx.external_auth.audit')

MASK = '$encrypted$'
AUTHENTICATOR_FIELDS = ('name', 'type', 'enabled', 'order', 'slug', 'create_objects', 'remove_users', 'auto_migrate_users_to_id')
MAP_FIELDS = ('name', 'authenticator_id', 'map_type', 'role', 'organization', 'team', 'revoke', 'triggers', 'order')


def _actor():
    from django.contrib.auth.models import User

    user = get_current_user()
    return user if isinstance(user, User) and user.pk else None


def record(operation, object1, changes, *, users=(), relationship=''):
    """Write one activity stream entry. Never raises: auditing must not break the change itself."""
    if not getattr(settings, 'ACTIVITY_STREAM_ENABLED', True):
        return None
    from awx.main.models import ActivityStream

    try:
        entry = ActivityStream(
            operation=operation, object1=object1, object2='', object_relationship_type=relationship, changes=json.dumps(changes, default=str), actor=_actor()
        )
        entry.save()
        for user in users:
            entry.user.add(user)
        return entry
    except Exception:
        logger.exception('Could not write the activity stream entry for %s %s', operation, object1)
        return None


def _secret_fields(authenticator):
    try:
        return list(getattr(get_authenticator_plugin(authenticator.type), 'configuration_encrypted_fields', []))
    except ImportError:
        return []


def _plain_configuration(authenticator):
    """Configuration with secrets decrypted. Freshly saved instances hold the encrypted form, loaded ones the plain form."""
    configuration = dict(authenticator.configuration or {})
    for field in _secret_fields(authenticator):
        value = configuration.get(field)
        if isinstance(value, str) and value:
            try:
                configuration[field] = ansible_encryption.decrypt_string(value)
            except Exception:
                pass
    return configuration


def _masked(authenticator, configuration):
    secrets = _secret_fields(authenticator)
    return {key: (MASK if key in secrets and value else value) for key, value in configuration.items()}


def _snapshot(instance, fields):
    data = {name: getattr(instance, name, None) for name in fields}
    if isinstance(instance, Authenticator):
        data['configuration'] = _masked(instance, _plain_configuration(instance))
    return data


def _diff(old, new):
    changes = {}
    for key in new:
        if key == 'configuration':
            old_c, new_c = old.get(key) or {}, new.get(key) or {}
            changed = {k: [old_c.get(k), new_c.get(k)] for k in set(old_c) | set(new_c) if old_c.get(k) != new_c.get(k)}
            if changed:
                changes[key] = changed
        elif old.get(key) != new.get(key):
            changes[key] = [old.get(key), new.get(key)]
    return changes


def _remember_old(sender, instance, **kwargs):
    instance._audit_before = None
    if instance.pk and not instance._state.adding:
        previous = sender.objects.filter(pk=instance.pk).first()
        if previous is not None:
            fields = AUTHENTICATOR_FIELDS if sender is Authenticator else MAP_FIELDS
            instance._audit_before = _snapshot(previous, fields)
            if sender is Authenticator:
                # the configuration of the old row, with the secret compared in plain text (encryption is not deterministic)
                instance._audit_before['configuration'] = _masked(previous, _plain_configuration(previous))
                instance._audit_secret_before = {k: dict(previous.configuration).get(k) for k in _secret_fields(previous)}


def _saved(sender, instance, created, **kwargs):
    object1 = 'authenticator' if sender is Authenticator else 'authenticator_map'
    fields = AUTHENTICATOR_FIELDS if sender is Authenticator else MAP_FIELDS
    new = _snapshot(instance, fields)
    if created:
        record('create', object1, new)
        return
    before = getattr(instance, '_audit_before', None)
    if before is None:
        return
    changes = _diff(before, new)
    # a secret that was replaced shows as the mask on both sides; say that it was changed by comparing the plain values
    if sender is Authenticator:
        secrets_before = getattr(instance, '_audit_secret_before', {})
        plain_new = _plain_configuration(instance)
        for key, old_plain in secrets_before.items():
            if old_plain is not None and plain_new.get(key) != old_plain:
                changes.setdefault('configuration', {})[key] = [MASK, MASK]
    if changes:
        record('update', object1, changes)


def _deleted(sender, instance, **kwargs):
    object1 = 'authenticator' if sender is Authenticator else 'authenticator_map'
    fields = AUTHENTICATOR_FIELDS if sender is Authenticator else MAP_FIELDS
    record('delete', object1, _snapshot(instance, fields))


def connect():
    for model in (Authenticator, AuthenticatorMap):
        pre_save.connect(_remember_old, sender=model, dispatch_uid=f'external_auth_audit_pre_{model.__name__}')
        post_save.connect(_saved, sender=model, dispatch_uid=f'external_auth_audit_post_{model.__name__}')
        post_delete.connect(_deleted, sender=model, dispatch_uid=f'external_auth_audit_del_{model.__name__}')


def record_linked_existing_user(user, authenticator, uid):
    """A first login took over an existing user: always logged and put in the activity stream."""
    logger.warning(
        'External login linked to EXISTING user %s (id %s) through authenticator %s (slug %s)', user.username, user.pk, authenticator.name, authenticator.slug
    )
    record(
        'update',
        'user',
        {'external_login_linked': {'authenticator': authenticator.name, 'slug': authenticator.slug, 'type': authenticator.type, 'uid': uid}},
        users=[user],
        relationship='external login linked to an existing user',
    )


__all__ = ['connect', 'record', 'record_linked_existing_user']
