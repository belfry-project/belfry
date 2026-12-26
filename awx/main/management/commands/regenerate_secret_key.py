import base64
import json
import os

from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from django.db import connection, transaction
from django.db.models.signals import post_save

from awx.conf import settings_registry
from awx.conf.migrations._legacy_auth import LEGACY_AUTH_PREFIX
from awx.conf.models import Setting
from awx.conf.signals import on_post_save_setting
from awx.main.models import (
    UnifiedJob,
    Credential,
    NotificationTemplate,
    Job,
    JobTemplate,
    WorkflowJob,
    WorkflowJobTemplate,
    WorkflowJobTemplateNode,
    WorkflowJobNode,
    JobLaunchConfig,
    Schedule,
)
from awx.main.utils.encryption import encrypt_field, decrypt_field, encrypt_value, decrypt_value, get_encryption_key

ARCHIVED_OAUTH2_APPLICATIONS = 'legacy_auth_oauth2application'

# Objects that keep the answers to password questions of a survey in extra_data (the keys are listed in survey_passwords)
EXTRA_DATA_MODELS = (Schedule, WorkflowJobTemplateNode, WorkflowJobNode, JobLaunchConfig)

OLD_KEY_ENV = 'TOWER_OLD_SECRET_KEY'

# An answer that can not be read is left as it is, and counted, for these: a finished job, the launch configuration of a job and a node of a
# finished workflow job only serve to relaunch an old job, which nobody can repair any more. They must not block a change of the key for ever.
FINISHED_STATUSES = ('successful', 'failed', 'error', 'canceled')

_FAILED = object()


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
        parser.add_argument(
            '--dry-run',
            dest='dry_run',
            action='store_true',
            default=False,
            help='Do everything, report what would change and what can not be read, then undo it all. The key is not changed.',
        )
        parser.add_argument(
            '--repair-only',
            dest='repair_only',
            action='store_true',
            default=False,
            help=(
                'Do not change the key. Only repair damage done by an older version of this command: restore "ASK" in credentials, '
                f'and, when the environment variable {OLD_KEY_ENV} holds the key from before that run, re-encrypt the answers to '
                'password questions of surveys that were missed (answers that nobody can repair in old jobs are left and counted).'
            ),
        )

    @transaction.atomic
    def handle(self, **options):
        self.old_key = settings.SECRET_KEY
        self.dry_run = bool(options.get('dry_run'))
        self.repair_only = bool(options.get('repair_only'))
        self.problems = []
        self.repaired_ask = []
        self.repaired_with_old_key = []
        self.reencrypted_extra_data = 0
        self.left_unreadable = 0
        # Key used before an earlier run of this command that did not re-encrypt every value (only used for answers to survey password questions)
        self.fallback_key = os.environ.get(OLD_KEY_ENV) or None
        if self.fallback_key == self.old_key:
            self.fallback_key = None
        if self.repair_only and options.get('use_custom_key'):
            raise CommandError('--repair-only does not change the key: do not combine it with --use-custom-key.')
        custom_key = os.environ.get("TOWER_SECRET_KEY")
        if self.repair_only:
            self.new_key = self.old_key
            self._credentials()
            if self.fallback_key:
                self._job_extra_vars()
                self._extra_data()
            return self._finish()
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
        self._job_extra_vars()
        self._extra_data()
        self._oauth2_applications_archive()
        self._authenticators()
        return self._finish()

    def _finish(self):
        # Everything is done in one transaction. A value that can not be read stops the whole command: nothing is changed,
        # so there is no database with some values under the new key and some under the old one, and the old key stays valid.
        if self.problems:
            lines = '\n'.join(f'  {type_} {pk}, field {field}' for type_, pk, field in self.problems)
            raise CommandError(
                f'Nothing was changed. {len(self.problems)} stored value(s) can not be read, so they can not be re-encrypted:\n{lines}\n'
                'The values are not shown. Enter each of them again (or delete the object) and run the command again. '
                'Use --dry-run to check first. Answers to survey password questions that were missed by an older run of this command '
                f'need the key from before that run in the environment variable {OLD_KEY_ENV}. Only unreadable answers in finished '
                'jobs, in the launch configuration of jobs and in nodes of finished workflow jobs are left as they are (counted in one warning); '
                'schedules, workflow template nodes, and jobs and nodes of workflows that are not finished stop the command.'
            )
        if self.left_unreadable:
            self.stderr.write(
                f'WARNING: {self.left_unreadable} password answer(s) in finished jobs, in the launch configuration of jobs and in nodes of finished '
                'workflow jobs can not be read. They were left as they are; those old jobs can not be relaunched with them.'
            )
        for pk, field in self.repaired_ask:
            self.stdout.write(f'Credential {pk}: field {field} set back to "ASK"')
        if self.repaired_ask or self.reencrypted_extra_data:
            self.stdout.write(f'{len(self.repaired_ask)} credential field(s) set back to "ASK"')
        if self.repair_only or self.fallback_key:
            self.stdout.write(f'{self.reencrypted_extra_data} survey password answer(s) re-encrypted' + (' with the old key' if self.fallback_key else ''))
        if self.dry_run:
            transaction.set_rollback(True)
            self.stdout.write('Dry run: nothing was changed, the key was not changed.')
            return None
        if self.repair_only:
            return None
        return self.new_key

    def _try(self, type_, pk, field, fn):
        # The error text can contain a part of the stored value, so it is never shown: only type, id and field
        try:
            return fn()
        except Exception:
            self.problems.append((type_, pk, field))
            return _FAILED

    def _notification_templates(self):
        for nt in NotificationTemplate.objects.iterator():
            CLASS_FOR_NOTIFICATION_TYPE = dict([(x[0], x[2]) for x in NotificationTemplate.NOTIFICATION_TYPES])
            notification_class = CLASS_FOR_NOTIFICATION_TYPE[nt.notification_type]
            for field in filter(lambda x: notification_class.init_parameters[x]['type'] == "password", notification_class.init_parameters):

                def convert(nt=nt, field=field):
                    nt.notification_configuration[field] = decrypt_field(nt, 'notification_configuration', subfield=field, secret_key=self.old_key)
                    nt.notification_configuration[field] = encrypt_field(nt, 'notification_configuration', subfield=field, secret_key=self.new_key)

                self._try('NotificationTemplate', nt.pk, f'notification_configuration.{field}', convert)
            nt.save()

    def _credentials(self):
        for credential in Credential.objects.iterator():
            askable = credential.credential_type.askable_fields
            changed = False
            for field_name in credential.credential_type.secret_fields:
                if field_name not in credential.inputs:
                    continue
                if field_name in askable and credential.inputs[field_name] == 'ASK':
                    # "ASK" is stored as plain text: the user is asked when the job starts
                    continue
                if self.repair_only and field_name not in askable:
                    continue
                plain = self._try('Credential', credential.pk, field_name, lambda: decrypt_field(credential, field_name, secret_key=self.old_key))
                if plain is _FAILED:
                    continue
                if field_name in askable and plain == 'ASK':
                    # Damage from an older version of this command: "ASK" was encrypted as if it were a password
                    credential.inputs[field_name] = 'ASK'
                    self.repaired_ask.append((credential.pk, field_name))
                    changed = True
                elif not self.repair_only:
                    credential.inputs[field_name] = plain
                    credential.inputs[field_name] = encrypt_field(credential, field_name, ask=True, secret_key=self.new_key)
                    changed = True
            if changed or (credential.credential_type.secret_fields and not self.repair_only):
                credential.save()

    def _unified_jobs(self):
        for uj in UnifiedJob.objects.iterator():
            if uj.start_args:

                def convert(uj=uj):
                    uj.start_args = decrypt_field(uj, 'start_args', secret_key=self.old_key)
                    uj.start_args = encrypt_field(uj, 'start_args', secret_key=self.new_key)

                if self._try(type(uj).__name__, uj.pk, 'start_args', convert) is not _FAILED:
                    uj.save()

    def _settings(self):
        # don't update the cache, the *actual* value isn't changing
        post_save.disconnect(on_post_save_setting, sender=Setting)
        for setting in Setting.objects.filter().order_by('pk'):
            # Rows archived by conf migrations 0011-0016 are no longer registered, but may hold secrets.
            if settings_registry.is_setting_encrypted(setting.key) or self._is_archived_encrypted(setting):

                def convert(setting=setting):
                    setting.value = decrypt_field(setting, 'value', secret_key=self.old_key)
                    setting.value = encrypt_field(setting, 'value', secret_key=self.new_key)

                if self._try('Setting', setting.pk, setting.key, convert) is not _FAILED:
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

                            def convert(field=field):
                                raw = decrypt_value(get_encryption_key('value', None, secret_key=self.old_key), field['default'])
                                field['default'] = encrypt_value(raw, pk=None, secret_key=self.new_key)

                            if self._try(_type.__name__, jt.pk, f"survey_spec, password question {field.get('variable')}", convert) is not _FAILED:
                                changed = True
                if changed:
                    jt.save(update_fields=["survey_spec"])

    def _job_extra_vars(self):
        """Answers to password questions of a survey saved in jobs and workflow jobs."""
        for model in (Job, WorkflowJob):
            for job in model.objects.exclude(survey_passwords={}).iterator():
                if not any(key in job.extra_vars for key in job.survey_passwords):
                    continue
                extra_vars = json.loads(job.extra_vars)
                changed = False
                for key in job.survey_passwords:
                    value = extra_vars.get(key)
                    if not isinstance(value, str) or not value.startswith('$encrypted$'):
                        continue
                    lenient = job.status in FINISHED_STATUSES
                    new_value = self._answer(model.__name__, job.pk, f'extra_vars, password question {key}', value, lenient=lenient)
                    if new_value is not None:
                        extra_vars[key] = new_value
                        changed = True
                if changed:
                    # update(): no signals, no other field is touched
                    model.objects.filter(pk=job.pk).update(extra_vars=json.dumps(extra_vars))

    def _extra_data(self):
        """Answers to password questions of a survey saved in schedules, workflow nodes and launch configurations of jobs."""
        for model in EXTRA_DATA_MODELS:
            queryset = model.objects.exclude(survey_passwords={})
            if model is WorkflowJobNode:
                queryset = queryset.select_related('workflow_job')
            for obj in queryset.iterator():
                extra_data = obj.extra_data
                if not isinstance(extra_data, dict) or not isinstance(obj.survey_passwords, dict):
                    continue
                changed = False
                for key in obj.survey_passwords:
                    value = extra_data.get(key)
                    if not isinstance(value, str) or not value.startswith('$encrypted$'):
                        continue
                    new_value = self._answer(model.__name__, obj.pk, f'extra_data, password question {key}', value, lenient=self._is_old_job_data(obj))
                    if new_value is not None:
                        extra_data[key] = new_value
                        changed = True
                if changed:
                    # update(): no signals, no entry in the activity stream, no other field is touched
                    model.objects.filter(pk=obj.pk).update(extra_data=extra_data)

    @staticmethod
    def _is_old_job_data(obj):
        if isinstance(obj, JobLaunchConfig):
            return True
        return isinstance(obj, WorkflowJobNode) and obj.workflow_job is not None and obj.workflow_job.status in FINISHED_STATUSES

    def _answer(self, type_, pk, field, value, lenient=False):
        """Return the new stored value, or None when the value is already right or can not be read (then it is in self.problems)."""

        def read(secret_key):
            return decrypt_value(get_encryption_key('value', None, secret_key=secret_key), value)

        def write(raw, secret_key):
            return encrypt_value(raw, pk=None, secret_key=secret_key)

        try:
            raw = read(self.old_key)
        except Exception:
            raw = _FAILED
        if raw is not _FAILED:
            if self.repair_only:
                return None  # already readable with the current key
            self.reencrypted_extra_data += 1
            return write(raw, self.new_key)
        # Not readable with the current key: an older run of this command missed it. Try the key from before that run.
        if self.fallback_key:
            try:
                raw = read(self.fallback_key)
            except Exception:
                raw = _FAILED
        if raw is _FAILED:
            if lenient:
                self.left_unreadable += 1
            else:
                self.problems.append((type_, pk, field))
            return None
        self.reencrypted_extra_data += 1
        return write(raw, self.new_key)

    def _authenticators(self):
        # Login method secrets and per-user data are encrypted by django-ansible-base with a key derived from SECRET_KEY only
        from awx.external_auth.secrets import reencrypt_authenticators

        skipped = reencrypt_authenticators(self.old_key, self.new_key, problems=self.problems)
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
                try:
                    raw = decrypt_value(get_encryption_key('value', None, secret_key=self.old_key), client_secret)
                except Exception:
                    self.problems.append((ARCHIVED_OAUTH2_APPLICATIONS, pk, 'client_secret'))
                    continue
                cursor.execute(f'UPDATE {table} SET client_secret = %s WHERE id = %s', [encrypt_value(raw, pk=None, secret_key=self.new_key), pk])
