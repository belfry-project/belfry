import json

from cryptography.fernet import InvalidToken
from django.test.utils import override_settings
from django.conf import settings
from django.core.management import call_command
import os
import pytest

from awx.main import models
from awx.conf.models import Setting
from awx.main.management.commands import regenerate_secret_key
from awx.main.utils.encryption import encrypt_field, decrypt_field, encrypt_value, decrypt_value, get_encryption_key

PREFIX = '$encrypted$UTF8$AESCBC$'


@pytest.mark.django_db
class TestKeyRegeneration:
    def test_encrypted_ssh_password(self, credential):
        # test basic decryption
        assert credential.inputs['password'].startswith(PREFIX)
        assert credential.get_input('password') == 'secret'

        # re-key the credential
        new_key = regenerate_secret_key.Command().handle()
        new_cred = models.Credential.objects.get(pk=credential.pk)
        assert credential.inputs['password'] != new_cred.inputs['password']

        # verify that the old SECRET_KEY doesn't work
        with pytest.raises(InvalidToken):
            new_cred.get_input('password')

        # verify that the new SECRET_KEY *does* work
        with override_settings(SECRET_KEY=new_key):
            assert new_cred.get_input('password') == 'secret'

    def test_encrypted_setting_values(self):
        # test basic decryption
        settings.REDHAT_PASSWORD = 'sensitive'
        s = Setting.objects.filter(key='REDHAT_PASSWORD').first()
        assert s.value.startswith(PREFIX)
        assert settings.REDHAT_PASSWORD == 'sensitive'

        # re-key the setting value
        new_key = regenerate_secret_key.Command().handle()
        new_setting = Setting.objects.filter(key='REDHAT_PASSWORD').first()
        assert s.value != new_setting.value

        # wipe out the local cache so the value is pulled from the DB again
        settings.cache.delete('REDHAT_PASSWORD')

        # verify that the old SECRET_KEY doesn't work
        settings._awx_conf_memoizedcache.clear()
        with pytest.raises(InvalidToken):
            settings.REDHAT_PASSWORD

        # verify that the new SECRET_KEY *does* work
        settings._awx_conf_memoizedcache.clear()
        with override_settings(SECRET_KEY=new_key):
            assert settings.REDHAT_PASSWORD == 'sensitive'

    def test_encrypted_notification_secrets(self, notification_template_with_encrypt):
        # test basic decryption
        nt = notification_template_with_encrypt
        nc = nt.notification_configuration
        assert nc['token'].startswith(PREFIX)

        Slack = nt.CLASS_FOR_NOTIFICATION_TYPE[nt.notification_type]

        class TestBackend(Slack):
            def __init__(self, *args, **kw):
                assert kw['token'] == 'token'

            def send_messages(self, messages):
                pass

        nt.CLASS_FOR_NOTIFICATION_TYPE['test'] = TestBackend
        nt.notification_type = 'test'
        nt.send('Subject', 'Body')

        # re-key the notification config
        new_key = regenerate_secret_key.Command().handle()
        new_nt = models.NotificationTemplate.objects.get(pk=nt.pk)
        assert nt.notification_configuration['token'] != new_nt.notification_configuration['token']

        # verify that the old SECRET_KEY doesn't work
        with pytest.raises(InvalidToken):
            new_nt.CLASS_FOR_NOTIFICATION_TYPE['test'] = TestBackend
            new_nt.notification_type = 'test'
            new_nt.send('Subject', 'Body')

        # verify that the new SECRET_KEY *does* work
        with override_settings(SECRET_KEY=new_key):
            new_nt.send('Subject', 'Body')

    def test_job_start_args(self, job_factory):
        # test basic decryption
        job = job_factory()
        job.start_args = json.dumps({'foo': 'bar'})
        job.start_args = encrypt_field(job, field_name='start_args')
        job.save()
        assert job.start_args.startswith(PREFIX)

        # re-key the start_args
        new_key = regenerate_secret_key.Command().handle()
        new_job = models.Job.objects.get(pk=job.pk)
        assert new_job.start_args != job.start_args

        # verify that the old SECRET_KEY doesn't work
        with pytest.raises(InvalidToken):
            decrypt_field(new_job, field_name='start_args')

        # verify that the new SECRET_KEY *does* work
        with override_settings(SECRET_KEY=new_key):
            assert json.loads(decrypt_field(new_job, field_name='start_args')) == {'foo': 'bar'}

    @pytest.mark.parametrize('cls', ('JobTemplate', 'WorkflowJobTemplate'))
    def test_survey_spec(self, inventory, project, survey_spec_factory, cls):
        params = {}
        if cls == 'JobTemplate':
            params['inventory'] = inventory
            params['project'] = project
        # test basic decryption
        jt = getattr(models, cls).objects.create(
            name='Example Template',
            survey_spec=survey_spec_factory([{'variable': 'secret_key', 'default': encrypt_value('donttell', pk=None), 'type': 'password'}]),
            survey_enabled=True,
            **params,
        )
        job = jt.create_unified_job()
        assert jt.survey_spec['spec'][0]['default'].startswith(PREFIX)
        assert job.survey_passwords == {'secret_key': '$encrypted$'}
        assert json.loads(job.decrypted_extra_vars())['secret_key'] == 'donttell'

        # re-key the extra_vars
        new_key = regenerate_secret_key.Command().handle()
        new_job = models.UnifiedJob.objects.get(pk=job.pk)
        assert new_job.extra_vars != job.extra_vars

        # verify that the old SECRET_KEY doesn't work
        with pytest.raises(InvalidToken):
            new_job.decrypted_extra_vars()

        # verify that the new SECRET_KEY *does* work
        with override_settings(SECRET_KEY=new_key):
            assert json.loads(new_job.decrypted_extra_vars())['secret_key'] == 'donttell'

    def test_use_custom_key_with_tower_secret_key_env_var(self):
        custom_key = 'MXSq9uqcwezBOChl/UfmbW1k4op+bC+FQtwPqgJ1u9XV'
        os.environ['TOWER_SECRET_KEY'] = custom_key
        new_key = call_command('regenerate_secret_key', '--use-custom-key')
        assert custom_key == new_key

    def test_use_custom_key_with_empty_tower_secret_key_env_var(self):
        os.environ['TOWER_SECRET_KEY'] = ''
        with pytest.raises(SystemExit) as e:
            call_command('regenerate_secret_key', '--use-custom-key')
        assert e.type == SystemExit
        assert e.value.code == 1

    def test_use_custom_key_with_no_tower_secret_key_env_var(self):
        os.environ.pop('TOWER_SECRET_KEY', None)
        with pytest.raises(SystemExit) as e:
            call_command('regenerate_secret_key', '--use-custom-key')
        assert e.type == SystemExit
        assert e.value.code == 1

    def test_with_tower_secret_key_env_var(self):
        custom_key = 'MXSq9uqcwezBOChl/UfmbW1k4op+bC+FQtwPqgJ1u9XV'
        os.environ['TOWER_SECRET_KEY'] = custom_key
        new_key = call_command('regenerate_secret_key')
        assert custom_key != new_key


@pytest.mark.django_db
class TestArchivedOAuth2Applications:
    """The migration that removed the OAuth 2 applications of AWX keeps them, with the client secret still encrypted."""

    TABLE = 'legacy_auth_oauth2application'

    def _archive(self, rows):
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute(f'CREATE TABLE {self.TABLE} (id integer PRIMARY KEY, client_id varchar(100), client_secret varchar(1024))')
            for pk, secret in rows:
                cursor.execute(f'INSERT INTO {self.TABLE} VALUES (%s, %s, %s)', [pk, f'client-{pk}', secret])

    def _secrets(self):
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute(f'SELECT id, client_secret FROM {self.TABLE} ORDER BY id')
            return dict(cursor.fetchall())

    def test_client_secret_is_reencrypted(self):
        old_key = settings.SECRET_KEY
        old_secret = encrypt_value('app-secret', pk=None, secret_key=old_key)
        self._archive([(1, old_secret), (2, ''), (3, 'not-encrypted')])

        new_key = call_command('regenerate_secret_key')

        secrets = self._secrets()
        assert secrets[1] != old_secret
        assert decrypt_value(get_encryption_key('value', None, secret_key=new_key), secrets[1]) == 'app-secret'
        with pytest.raises(InvalidToken):
            decrypt_value(get_encryption_key('value', None, secret_key=old_key), secrets[1])
        # rows without an encrypted secret are left as they are
        assert secrets[2] == '' and secrets[3] == 'not-encrypted'

    def test_without_archive_table(self):
        call_command('regenerate_secret_key')
