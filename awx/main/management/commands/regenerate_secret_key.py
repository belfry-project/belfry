import base64
import json
import os

from django.core.management.base import BaseCommand
from django.conf import settings
from django.db import connection, transaction
from django.db.models.signals import post_save

from awx.conf import settings_registry
from awx.conf.migrations._legacy_auth import LEGACY_AUTH_PREFIX
from awx.conf.models import Setting
from awx.conf.signals import on_post_save_setting
from awx.main.models import UnifiedJob, Credential, NotificationTemplate, Job, JobTemplate, WorkflowJob, WorkflowJobTemplate
from awx.main.utils.encryption import encrypt_field, decrypt_field, encrypt_value, decrypt_value, get_encryption_key

ARCHIVED_OAUTH2_APPLICATIONS = 'legacy_auth_oauth2application'


class Command(BaseCommand):
    """
    Re-encrypt every secret in the database, using regenerated new SECRET_KEY or user provided key.
    """

    def add_arguments(self, parser):
        parser.add_argument(
            '--use-custom-key',
            dest='use_custom_key',
            action='store_true',
            default=False,
            help='Use existing key provided as TOWER_SECRET_KEY environment variable',
        )

    @transaction.atomic
    def handle(self, **options):
        self.old_key = settings.SECRET_KEY
        custom_key = os.environ.get("TOWER_SECRET_KEY")
        if options.get("use_custom_key"):
            if custom_key:
                self.new_key = custom_key
            else:
                print("Use custom key was specified but the env var TOWER_SECRET_KEY was not available")
                import sys

                sys.exit(1)
        else:
            self.new_key = base64.encodebytes(os.urandom(33)).decode().rstrip()
        self._notification_templates()
        self._credentials()
        self._unified_jobs()
        self._settings()
        self._survey_passwords()
        self._oauth2_applications_archive()
        self._authenticators()
        return self.new_key

    def _notification_templates(self):
        for nt in NotificationTemplate.objects.iterator():
            CLASS_FOR_NOTIFICATION_TYPE = dict([(x[0], x[2]) for x in NotificationTemplate.NOTIFICATION_TYPES])
            notification_class = CLASS_FOR_NOTIFICATION_TYPE[nt.notification_type]
            for field in filter(lambda x: notification_class.init_parameters[x]['type'] == "password", notification_class.init_parameters):
                nt.notification_configuration[field] = decrypt_field(nt, 'notification_configuration', subfield=field, secret_key=self.old_key)
                nt.notification_configuration[field] = encrypt_field(nt, 'notification_configuration', subfield=field, secret_key=self.new_key)
            nt.save()

    def _credentials(self):
        for credential in Credential.objects.iterator():
            for field_name in credential.credential_type.secret_fields:
                if field_name in credential.inputs:
                    credential.inputs[field_name] = decrypt_field(credential, field_name, secret_key=self.old_key)
                    credential.inputs[field_name] = encrypt_field(credential, field_name, secret_key=self.new_key)
                credential.save()

    def _unified_jobs(self):
        for uj in UnifiedJob.objects.iterator():
            if uj.start_args:
                uj.start_args = decrypt_field(uj, 'start_args', secret_key=self.old_key)
                uj.start_args = encrypt_field(uj, 'start_args', secret_key=self.new_key)
                uj.save()

    def _settings(self):
        # don't update the cache, the *actual* value isn't changing
        post_save.disconnect(on_post_save_setting, sender=Setting)
        for setting in Setting.objects.filter().order_by('pk'):
            # Rows archived by conf migrations 0011-0016 are no longer registered, but may hold secrets.
            if settings_registry.is_setting_encrypted(setting.key) or self._is_archived_encrypted(setting):
                setting.value = decrypt_field(setting, 'value', secret_key=self.old_key)
                setting.value = encrypt_field(setting, 'value', secret_key=self.new_key)
                setting.save()

    @staticmethod
    def _is_archived_encrypted(setting):
        return setting.key.startswith(LEGACY_AUTH_PREFIX) and isinstance(setting.value, str) and setting.value.startswith('$encrypted$')

    def _survey_passwords(self):
        for _type in (JobTemplate, WorkflowJobTemplate):
            for jt in _type.objects.exclude(survey_spec={}):
                changed = False
                if jt.survey_spec.get('spec', []):
                    for field in jt.survey_spec['spec']:
                        if field.get('type') == 'password' and field.get('default', ''):
                            raw = decrypt_value(get_encryption_key('value', None, secret_key=self.old_key), field['default'])
                            field['default'] = encrypt_value(raw, pk=None, secret_key=self.new_key)
                            changed = True
                if changed:
                    jt.save(update_fields=["survey_spec"])

        for _type in (Job, WorkflowJob):
            for job in _type.objects.exclude(survey_passwords={}).iterator():
                changed = False
                for key in job.survey_passwords:
                    if key in job.extra_vars:
                        extra_vars = json.loads(job.extra_vars)
                        if not extra_vars.get(key):
                            continue
                        raw = decrypt_value(get_encryption_key('value', None, secret_key=self.old_key), extra_vars[key])
                        extra_vars[key] = encrypt_value(raw, pk=None, secret_key=self.new_key)
                        job.extra_vars = json.dumps(extra_vars)
                        changed = True
                if changed:
                    job.save(update_fields=["extra_vars"])

    def _authenticators(self):
        # Login method secrets and per-user data are encrypted by django-ansible-base with a key derived from SECRET_KEY only
        from awx.external_auth.secrets import reencrypt_authenticators

        skipped = reencrypt_authenticators(self.old_key, self.new_key)
        for name in skipped:
            self.stderr.write(
                f'WARNING: login method "{name}" was skipped: its plugin can not be imported, so it is not known which of its settings are secret. '
                'Its secrets are still encrypted with the old key and will not work with the new one.'
            )

    def _oauth2_applications_archive(self):
        # The migration that removed the OAuth 2 applications of AWX kept them in an archive table, with the client secret
        # still encrypted (key derived from the secret key only, as for survey passwords). Belfry does not use these rows.
        if ARCHIVED_OAUTH2_APPLICATIONS not in connection.introspection.table_names():
            return
        qn = connection.ops.quote_name
        table = qn(ARCHIVED_OAUTH2_APPLICATIONS)
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT id, client_secret FROM {table}')
            rows = cursor.fetchall()
            for pk, client_secret in rows:
                if not client_secret or not client_secret.startswith('$encrypted$'):
                    continue
                raw = decrypt_value(get_encryption_key('value', None, secret_key=self.old_key), client_secret)
                cursor.execute(f'UPDATE {table} SET client_secret = %s WHERE id = %s', [encrypt_value(raw, pk=None, secret_key=self.new_key), pk])
