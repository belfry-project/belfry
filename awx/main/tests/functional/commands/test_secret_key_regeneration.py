import json
from io import StringIO

from cryptography.fernet import InvalidToken
from django.test.utils import override_settings
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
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


JUNK = '$encrypted$not-a-real-token-xyzzy'


def _survey_values(key, **by_name):
    return {name: encrypt_value(value, pk=None, secret_key=key) for name, value in by_name.items()}


@pytest.fixture(autouse=True)
def _no_managed_credential_types(db):
    # With migrations the managed credential types already exist, the fixtures below create their own
    models.CredentialType.objects.all().delete()


@pytest.fixture
def secret_objects(organization, project, inventory, credentialtype_ssh):
    """One object of every kind that keeps the answer to a password question of a survey, plus credentials."""
    key = settings.SECRET_KEY
    jt = models.JobTemplate.objects.create(name='jt', project=project, inventory=inventory, playbook='helloworld.yml', organization=organization)
    wfjt = models.WorkflowJobTemplate.objects.create(name='wfjt', organization=organization)
    wfj = models.WorkflowJob.objects.create(name='wfj', workflow_job_template=wfjt)
    job = models.Job.objects.create(name='job', job_template=jt, project=project, inventory=inventory, playbook='helloworld.yml')
    marker = {'pw': '$encrypted$'}

    def data(secret):
        return {'pw': encrypt_value(secret, pk=None, secret_key=key), 'plain': 'visible'}

    objs = {
        'schedule': models.Schedule.objects.create(
            name='s',
            unified_job_template=jt,
            rrule='DTSTART:20300101T000000Z RRULE:FREQ=DAILY;INTERVAL=1',
            extra_data=data('schedule-secret'),
            survey_passwords=marker,
        ),
        'wfjt_node': models.WorkflowJobTemplateNode.objects.create(
            workflow_job_template=wfjt, identifier='n1', unified_job_template=jt, extra_data=data('wfjt-node-secret'), survey_passwords=marker
        ),
        'wfj_node': models.WorkflowJobNode.objects.create(
            workflow_job=wfj, identifier='n1', unified_job_template=jt, extra_data=data('wfj-node-secret'), survey_passwords=marker
        ),
        'launch_config': models.JobLaunchConfig.objects.create(job=job, extra_data=data('launch-config-secret'), survey_passwords=marker),
    }
    objs['plain_cred'] = models.Credential.objects.create(
        credential_type=credentialtype_ssh, name='plain', inputs={'username': 'u', 'password': 'plainpw', 'become_password': 'plainbecome'}
    )
    objs['ask_cred'] = models.Credential.objects.create(
        credential_type=credentialtype_ssh, name='ask', inputs={'username': 'u', 'password': 'ASK', 'become_password': 'ASK', 'ssh_key_unlock': 'ASK'}
    )
    return objs


SECRETS = {
    'schedule': 'schedule-secret',
    'wfjt_node': 'wfjt-node-secret',
    'wfj_node': 'wfj-node-secret',
    'launch_config': 'launch-config-secret',
}


def _raw_extra_secret(obj):
    return type(obj).objects.get(pk=obj.pk).extra_data['pw']


def _read_extra(obj, key):
    return decrypt_value(get_encryption_key('value', None, secret_key=key), _raw_extra_secret(obj))


@pytest.mark.django_db
class TestSecretsOfSurveysAndAsk:
    def test_answers_in_extra_data_are_reencrypted(self, secret_objects):
        old_key = settings.SECRET_KEY
        new_key = call_command('regenerate_secret_key')
        for name, secret in SECRETS.items():
            obj = secret_objects[name]
            assert _read_extra(obj, new_key) == secret, name
            with pytest.raises(InvalidToken):
                _read_extra(obj, old_key)
            assert type(obj).objects.get(pk=obj.pk).extra_data['plain'] == 'visible'
            assert type(obj).objects.get(pk=obj.pk).survey_passwords == {'pw': '$encrypted$'}

    def test_ask_stays_ask_and_passwords_are_reencrypted(self, secret_objects):
        new_key = call_command('regenerate_secret_key')
        ask = models.Credential.objects.get(pk=secret_objects['ask_cred'].pk)
        assert ask.inputs['password'] == 'ASK' and ask.inputs['become_password'] == 'ASK' and ask.inputs['ssh_key_unlock'] == 'ASK'
        plain = models.Credential.objects.get(pk=secret_objects['plain_cred'].pk)
        with override_settings(SECRET_KEY=new_key):
            assert plain.get_input('password') == 'plainpw'
            assert plain.get_input('become_password') == 'plainbecome'

    def test_value_that_can_not_be_read_stops_everything_and_changes_nothing(self, secret_objects, capsys):
        bad = secret_objects['plain_cred']
        models.Credential.objects.filter(pk=bad.pk).update(inputs={'username': 'u', 'password': JUNK})
        bad_schedule = secret_objects['schedule']
        models.Schedule.objects.filter(pk=bad_schedule.pk).update(extra_data={'pw': JUNK})
        before = {n: _raw_extra_secret(secret_objects[n]) for n in ('wfjt_node', 'wfj_node', 'launch_config')}
        before_cred = dict(models.Credential.objects.values_list('pk', 'inputs'))

        with pytest.raises(CommandError) as e:
            call_command('regenerate_secret_key')

        message = str(e.value)
        assert f'Credential {bad.pk}, field password' in message
        assert f'Schedule {bad_schedule.pk}, field extra_data, password question pw' in message
        assert 'xyzzy' not in message and 'not-a-real-token' not in message
        assert 'Nothing was changed' in message
        # nothing was changed: the readable values still use the old key
        for name, raw in before.items():
            assert _raw_extra_secret(secret_objects[name]) == raw
            assert _read_extra(secret_objects[name], settings.SECRET_KEY) == SECRETS[name]
        assert dict(models.Credential.objects.values_list('pk', 'inputs')) == before_cred

    def test_dry_run_changes_nothing_and_gives_no_key(self, secret_objects):
        raw = _raw_extra_secret(secret_objects['schedule'])
        result = call_command('regenerate_secret_key', '--dry-run')
        assert not result
        assert _raw_extra_secret(secret_objects['schedule']) == raw

    def test_dry_run_reports_unreadable_values(self, secret_objects):
        models.Schedule.objects.filter(pk=secret_objects['schedule'].pk).update(extra_data={'pw': JUNK})
        with pytest.raises(CommandError):
            call_command('regenerate_secret_key', '--dry-run')


def _damage_ask(credential, key):
    """What an older run of the command did: the text ASK was encrypted like a password."""
    inputs = dict(models.Credential.objects.get(pk=credential.pk).inputs)
    for field in ('password', 'become_password', 'ssh_key_unlock'):
        inputs[field] = _encrypt_for(credential, field, 'ASK', key)
    models.Credential.objects.filter(pk=credential.pk).update(inputs=inputs)


def _encrypt_for(credential, field, value, key):
    from types import SimpleNamespace

    return encrypt_field(SimpleNamespace(pk=credential.pk, inputs={field: value}), field, secret_key=key)


@pytest.mark.django_db
class TestRepairOfEarlierRuns:
    def test_ask_is_set_back_during_a_normal_run(self, secret_objects):
        ask = secret_objects['ask_cred']
        _damage_ask(ask, settings.SECRET_KEY)
        assert models.Credential.objects.get(pk=ask.pk).inputs['password'].startswith(PREFIX)
        call_command('regenerate_secret_key')
        inputs = models.Credential.objects.get(pk=ask.pk).inputs
        assert (inputs['password'], inputs['become_password'], inputs['ssh_key_unlock']) == ('ASK', 'ASK', 'ASK')

    def test_repair_only_sets_ask_back_and_changes_nothing_else(self, secret_objects):
        ask = secret_objects['ask_cred']
        _damage_ask(ask, settings.SECRET_KEY)
        plain_before = models.Credential.objects.get(pk=secret_objects['plain_cred'].pk).inputs
        schedule_before = _raw_extra_secret(secret_objects['schedule'])
        key = settings.SECRET_KEY
        result = call_command('regenerate_secret_key', '--repair-only')
        assert not result  # no new key
        inputs = models.Credential.objects.get(pk=ask.pk).inputs
        assert (inputs['password'], inputs['become_password'], inputs['ssh_key_unlock']) == ('ASK', 'ASK', 'ASK')
        assert models.Credential.objects.get(pk=secret_objects['plain_cred'].pk).inputs == plain_before
        assert _raw_extra_secret(secret_objects['schedule']) == schedule_before
        assert settings.SECRET_KEY == key

    def test_repair_only_dry_run_shows_but_does_not_repair(self, secret_objects):
        ask = secret_objects['ask_cred']
        _damage_ask(ask, settings.SECRET_KEY)
        before = models.Credential.objects.get(pk=ask.pk).inputs
        out = StringIO()
        call_command('regenerate_secret_key', '--repair-only', '--dry-run', stdout=out)
        assert f'Credential {ask.pk}: field password set back to "ASK"' in out.getvalue()
        assert models.Credential.objects.get(pk=ask.pk).inputs == before

    def _missed_by_old_run(self, secret_objects):
        """Installation that changed the key with an older version: the answers are still under the key from before."""
        older_key = 'the-key-from-before-the-earlier-run'
        for name, secret in SECRETS.items():
            obj = secret_objects[name]
            type(obj).objects.filter(pk=obj.pk).update(extra_data={'pw': encrypt_value(secret, pk=None, secret_key=older_key), 'plain': 'visible'})
        return older_key

    def test_repair_only_reencrypts_answers_with_the_old_key_from_the_environment(self, secret_objects, monkeypatch):
        older_key = self._missed_by_old_run(secret_objects)
        monkeypatch.setenv('TOWER_OLD_SECRET_KEY', older_key)
        out = StringIO()
        call_command('regenerate_secret_key', '--repair-only', stdout=out)
        for name, secret in SECRETS.items():
            assert _read_extra(secret_objects[name], settings.SECRET_KEY) == secret
        assert older_key not in out.getvalue()

    def test_repair_only_without_the_old_key_leaves_the_answers_alone(self, secret_objects, monkeypatch):
        monkeypatch.delenv('TOWER_OLD_SECRET_KEY', raising=False)
        self._missed_by_old_run(secret_objects)
        before = _raw_extra_secret(secret_objects['schedule'])
        call_command('regenerate_secret_key', '--repair-only')
        assert _raw_extra_secret(secret_objects['schedule']) == before

    def test_normal_run_with_the_old_key_moves_all_answers_to_the_new_key(self, secret_objects, monkeypatch):
        older_key = self._missed_by_old_run(secret_objects)
        # one answer is already right (saved after the earlier run)
        fine = secret_objects['wfj_node']
        models.WorkflowJobNode.objects.filter(pk=fine.pk).update(extra_data={'pw': encrypt_value('wfj-node-secret', pk=None)})
        monkeypatch.setenv('TOWER_OLD_SECRET_KEY', older_key)
        new_key = call_command('regenerate_secret_key')
        for name, secret in SECRETS.items():
            assert _read_extra(secret_objects[name], new_key) == secret, name

    def test_old_key_that_does_not_fit_stops_with_a_message(self, secret_objects, monkeypatch):
        self._missed_by_old_run(secret_objects)
        monkeypatch.setenv('TOWER_OLD_SECRET_KEY', 'a-wrong-key')
        with pytest.raises(CommandError) as e:
            call_command('regenerate_secret_key', '--repair-only')
        assert 'a-wrong-key' not in str(e.value)
        assert 'Schedule' in str(e.value) and 'WorkflowJobNode' in str(e.value)


@pytest.mark.django_db
class TestUnreadableAnswersInOldJobs:
    """Launch configurations of jobs and nodes of finished workflow jobs can not be repaired by anybody: they must not block the key change."""

    @staticmethod
    def _break(obj):
        type(obj).objects.filter(pk=obj.pk).update(extra_data={'pw': encrypt_value('x', pk=None, secret_key='a-key-that-is-gone'), 'plain': 'visible'})

    def test_old_job_data_is_left_counted_and_the_run_goes_on(self, secret_objects):
        models.WorkflowJob.objects.filter(pk=secret_objects['wfj_node'].workflow_job_id).update(status='successful')
        self._break(secret_objects['launch_config'])
        self._break(secret_objects['wfj_node'])
        broken = {n: _raw_extra_secret(secret_objects[n]) for n in ('launch_config', 'wfj_node')}
        err = StringIO()
        new_key = call_command('regenerate_secret_key', stderr=err)
        assert new_key
        assert '2 password answer(s)' in err.getvalue() and 'a-key-that-is-gone' not in err.getvalue()
        for name, raw in broken.items():
            assert _raw_extra_secret(secret_objects[name]) == raw  # left as it was
        for name in ('schedule', 'wfjt_node'):
            assert _read_extra(secret_objects[name], new_key) == SECRETS[name]

    @pytest.mark.parametrize('name', ['schedule', 'wfjt_node', 'wfj_node'])
    def test_other_objects_still_stop_the_command(self, secret_objects, name):
        # the workflow job of wfj_node is still new, not finished
        self._break(secret_objects[name])
        with pytest.raises(CommandError) as e:
            call_command('regenerate_secret_key')
        assert type(secret_objects[name]).__name__ in str(e.value)


@pytest.mark.django_db
class TestAnswersInJobs:
    """A relaunch made while an answer was damaged copies the unreadable answer into the variables of the new job."""

    OLDER_KEY = 'the-key-from-before-the-earlier-run'

    def _job(self, model, status, key=OLDER_KEY):
        extra_vars = {'pw': encrypt_value('job-secret', pk=None, secret_key=key), 'plain': 'visible'}
        return model.objects.create(name='old', status=status, extra_vars=json.dumps(extra_vars), survey_passwords={'pw': '$encrypted$'})

    @staticmethod
    def _vars(job):
        return json.loads(type(job).objects.get(pk=job.pk).extra_vars)

    def _read(self, job, key):
        return decrypt_value(get_encryption_key('value', None, secret_key=key), self._vars(job)['pw'])

    @pytest.mark.parametrize('model', [models.Job, models.WorkflowJob])
    @pytest.mark.parametrize('status', ['successful', 'failed', 'error', 'canceled'])
    def test_finished_job_does_not_block_the_key_change(self, model, status):
        broken = self._job(model, status)
        fine = self._job(model, status, key=settings.SECRET_KEY)
        before = self._vars(broken)
        err = StringIO()
        new_key = call_command('regenerate_secret_key', stderr=err)
        assert self._vars(broken) == before
        assert '1 password answer(s)' in err.getvalue()
        assert self._read(fine, new_key) == 'job-secret'

    @pytest.mark.parametrize('model', [models.Job, models.WorkflowJob])
    @pytest.mark.parametrize('status', ['new', 'pending', 'waiting', 'running'])
    def test_job_that_is_not_finished_stops_the_command(self, model, status):
        job = self._job(model, status)
        with pytest.raises(CommandError) as e:
            call_command('regenerate_secret_key')
        assert f'{model.__name__} {job.pk}, field extra_vars, password question pw' in str(e.value)

    @pytest.mark.parametrize('model', [models.Job, models.WorkflowJob])
    def test_repair_with_the_old_key(self, model, monkeypatch):
        broken = self._job(model, 'error')
        fine = self._job(model, 'successful', key=settings.SECRET_KEY)
        fine_before = self._vars(fine)
        monkeypatch.setenv('TOWER_OLD_SECRET_KEY', self.OLDER_KEY)
        out = StringIO()
        call_command('regenerate_secret_key', '--repair-only', stdout=out)
        assert '1 survey password answer(s) re-encrypted' in out.getvalue()
        assert self._read(broken, settings.SECRET_KEY) == 'job-secret'
        assert self._vars(broken)['plain'] == 'visible'
        assert self._vars(fine) == fine_before

    def test_key_change_with_the_old_key(self, monkeypatch):
        job = self._job(models.Job, 'error')
        monkeypatch.setenv('TOWER_OLD_SECRET_KEY', self.OLDER_KEY)
        new_key = call_command('regenerate_secret_key')
        assert self._read(job, new_key) == 'job-secret'
