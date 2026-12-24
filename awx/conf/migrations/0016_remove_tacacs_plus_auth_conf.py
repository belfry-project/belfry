from django.db import migrations

from awx.conf.migrations._legacy_auth import archive_auth_conf, restore_auth_conf

TACACS_PLUS_AUTH_CONF_KEYS = [
    'TACACSPLUS_HOST',
    'TACACSPLUS_PORT',
    'TACACSPLUS_SECRET',
    'TACACSPLUS_SESSION_TIMEOUT',
    'TACACSPLUS_AUTH_PROTOCOL',
    'TACACSPLUS_REM_ADDR',
]


def remove_tacacs_plus_auth_conf(apps, scheme_editor):
    # Keep the rows (renamed to LEGACY_AUTH__<key>) for a later import instead of deleting them.
    archive_auth_conf(apps, TACACS_PLUS_AUTH_CONF_KEYS)


def restore_tacacs_plus_auth_conf(apps, scheme_editor):
    restore_auth_conf(apps, TACACS_PLUS_AUTH_CONF_KEYS)


class Migration(migrations.Migration):
    dependencies = [
        ('conf', '0015_remove_social_oauth_conf'),
    ]

    operations = [
        migrations.RunPython(remove_tacacs_plus_auth_conf, restore_tacacs_plus_auth_conf),
    ]
