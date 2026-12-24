from django.db import migrations

from awx.conf.migrations._legacy_auth import archive_auth_conf, restore_auth_conf

RADIUS_AUTH_CONF_KEYS = [
    'RADIUS_SERVER',
    'RADIUS_PORT',
    'RADIUS_SECRET',
]


def remove_radius_auth_conf(apps, scheme_editor):
    # Keep the rows (renamed to LEGACY_AUTH__<key>) for a later import instead of deleting them.
    archive_auth_conf(apps, RADIUS_AUTH_CONF_KEYS)


def restore_radius_auth_conf(apps, scheme_editor):
    restore_auth_conf(apps, RADIUS_AUTH_CONF_KEYS)


class Migration(migrations.Migration):
    dependencies = [
        ('conf', '0012_remove_oidc_auth_conf'),
    ]

    operations = [
        migrations.RunPython(remove_radius_auth_conf, restore_radius_auth_conf),
    ]
