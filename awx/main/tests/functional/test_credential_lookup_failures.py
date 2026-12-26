"""A lookup in an external vault that is slow or fails: the error names the credential and the field, never a secret value."""

import time
from unittest import mock

import pytest
import requests
from dispatcherd.worker.exceptions import DispatcherCancel

from awx.main.models import Credential, CredentialInputSource, CredentialType, ExecutionEnvironment, Job
from awx.main.tests.unit.utils.test_lookup_deadline import server
from awx.main.utils.external_credentials import CredentialLookupError


@pytest.fixture(autouse=True)
def _no_managed_credential_types(db):
    # a database made with migrations already has the managed credential types that the fixtures create
    CredentialType.objects.all().delete()


@pytest.fixture
def input_source(vault_credential, external_credential):
    return CredentialInputSource.objects.create(
        target_credential=vault_credential, source_credential=external_credential, input_field_name='vault_password', metadata={'key': 'k'}
    )


def backend_calling(url):
    def backend(**kwargs):
        return requests.get(url, timeout=None).text  # like a plugin without a time limit of its own

    return backend


@pytest.mark.django_db
def test_a_vault_that_never_answers_fails_with_credential_and_field(input_source, settings):
    settings.CREDENTIAL_LOOKUP_TIME_LIMIT = 5
    with server(delay=3600) as url, mock.patch.object(input_source.source_credential.credential_type.plugin, 'backend', backend_calling(url)):
        start = time.monotonic()
        with pytest.raises(CredentialLookupError) as e:
            input_source.get_input_value()
        took = time.monotonic() - start
    assert 4.5 < took < 40
    message = str(e.value)
    assert "'test-cred'" in message and "'vault_password'" in message and 'did not answer in time' in message and '5 seconds' in message


@pytest.mark.django_db
def test_a_slow_vault_that_answers_in_time_still_works(input_source, settings):
    settings.CREDENTIAL_LOOKUP_TIME_LIMIT = 10
    with server(delay=2) as url, mock.patch.object(input_source.source_credential.credential_type.plugin, 'backend', backend_calling(url)):
        assert input_source.get_input_value() == 'ok'


@pytest.mark.django_db
def test_other_errors_name_credential_field_and_reason_without_secret_values(input_source):
    def backend(**kwargs):
        raise RuntimeError('Error retrieving secret: login failed for token %s' % kwargs['token'])

    with mock.patch.object(input_source.source_credential.credential_type.plugin, 'backend', backend):
        with pytest.raises(CredentialLookupError) as e:
            input_source.get_input_value()
    message = str(e.value)
    assert "'test-cred'" in message and "'vault_password'" in message and 'RuntimeError' in message and 'login failed' in message
    assert 'secret1' not in message  # the token of the source credential


@pytest.mark.django_db
@pytest.mark.parametrize('swallowed_by_plugin', [False, True])
def test_a_canceled_job_is_not_a_failed_lookup(input_source, swallowed_by_plugin):
    def backend(**kwargs):
        try:
            raise DispatcherCancel()  # what the dispatcher raises in the middle of the code when a job is canceled
        except DispatcherCancel as exc:
            if swallowed_by_plugin:
                raise RuntimeError('Authentication failed') from exc
            raise

    with mock.patch.object(input_source.source_credential.credential_type.plugin, 'backend', backend):
        with pytest.raises(DispatcherCancel):
            input_source.get_input_value()


@pytest.mark.django_db
def test_the_job_fails_and_says_which_credential_and_field(input_source, job_template, inventory, project, settings, tmp_path):
    from awx.main.tasks.jobs import RunJob

    settings.CREDENTIAL_LOOKUP_TIME_LIMIT = 5
    settings.AWX_ISOLATION_BASE_PATH = str(tmp_path)
    (tmp_path / 'proj' / 'x').mkdir(parents=True)
    settings.PROJECTS_ROOT = str(tmp_path / 'proj')
    project.local_path, project.scm_type, project.scm_url = 'x', '', ''
    project.save()
    job_template.credentials.add(input_source.target_credential)
    job_template.project, job_template.inventory = project, inventory
    job_template.execution_environment = ExecutionEnvironment.objects.create(name='ee', image='x')
    job_template.save()
    job = job_template.create_unified_job()
    Job.objects.filter(pk=job.pk).update(status='running')
    # the test suite replaces the input sources of credentials by an empty list; here they are needed
    real_dynamic_fields = property(lambda self: [o.input_field_name for o in self.input_sources.all()])
    with server(delay=3600) as url, mock.patch.object(input_source.source_credential.credential_type.plugin, 'backend', backend_calling(url)):
        with (
            mock.patch.object(Credential, 'dynamic_input_fields', real_dynamic_fields),
            mock.patch('awx.main.tasks.jobs.AWXReceptorJob'),
            mock.patch('awx.main.tasks.jobs.create_partition'),
        ):  # partitions of the events table are for PostgreSQL only
            with pytest.raises(Exception, match='encountered an error'):  # the task reports the failed job after saving it
                RunJob().run(job.pk)
    job = Job.objects.get(pk=job.pk)
    assert job.status in ('error', 'failed')
    assert "'test-cred'" in job.job_explanation and "'vault_password'" in job.job_explanation and 'did not answer in time' in job.job_explanation
