"""Helpers for the migrations that retire the external login settings.

AWX 24.6.1 stored the LDAP, SAML, OIDC, RADIUS, TACACS+ and social login
settings in conf_setting. Instead of deleting those rows, the migrations rename
the key to LEGACY_AUTH__<key>. The row keeps its pk and value. Encrypted values
are derived from the secret key, the row pk and the field name 'value' (see
awx.main.utils.encryption.get_encryption_key), never from the setting key, so
they stay decryptable after the rename.

Nothing registers the LEGACY_AUTH__ keys, so the settings API, the settings
cache and the settings loader ignore them.
"""

LEGACY_AUTH_PREFIX = 'LEGACY_AUTH__'


def archive_auth_conf(apps, keys):
    Setting = apps.get_model('conf', 'Setting')
    for setting in Setting.objects.filter(key__in=keys):
        # Not a bulk update: keep it simple and keep pk and value untouched.
        setting.key = LEGACY_AUTH_PREFIX + setting.key
        setting.save(update_fields=['key'])


def restore_auth_conf(apps, keys):
    """Reverse of archive_auth_conf (used when migrating backwards, e.g. in tests)."""
    Setting = apps.get_model('conf', 'Setting')
    for setting in Setting.objects.filter(key__in=[LEGACY_AUTH_PREFIX + key for key in keys]):
        setting.key = setting.key[len(LEGACY_AUTH_PREFIX) :]
        setting.save(update_fields=['key'])
