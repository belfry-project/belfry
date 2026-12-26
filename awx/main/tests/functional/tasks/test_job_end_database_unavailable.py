"""The database is unavailable at the moment a job ends.

The result of the job comes from the worker. Waiting for the database or giving up on a side effect (the event
queries of the collections) must never change it: a failed job stays failed, a successful job stays successful, and
what is lost is said in job_explanation. An error that did come out of the run is saved as error, never as successful.
"""

import json
from unittest import mock

import pytest
from django.db import InterfaceError, OperationalError

from awx.main.models import Job
from awx.main.models.event_query import EventQuery
from awx.main.tasks import callback as callback_module
from awx.main.tasks.callback import DATABASE_UNAVAILABLE_AT_END, RunnerCallback

QUERIES = {'installed_collections': {'ns.coll': {'version': '1.0.0', 'host_query': {'q': 1}}}, 'ansible_version': '2.19'}


@pytest.fixture
def artifact_dir(tmp_path, settings):
    settings.INDIRECT_NODE_COUNTING_ENABLED = True
    (tmp_path / 'ansible_data.json').write_text(json.dumps(QUERIES))
    return str(tmp_path)


def failing_save(failures, error=OperationalError):
    real_save = EventQuery.save
    state = {'left': failures}

    def save(self, *args, **kwargs):
        if state['left'] > 0:
            state['left'] -= 1
            raise error('connection to server failed: remaining connection slots are reserved')
        return real_save(self, *args, **kwargs)

    return mock.patch.object(EventQuery, 'save', save)


@pytest.mark.django_db
@pytest.mark.parametrize('error', [OperationalError, InterfaceError])
def test_artifacts_wait_for_the_database_and_are_saved(artifact_dir, error):
    callback = RunnerCallback(model=Job)
    with failing_save(1, error), mock.patch.object(callback_module, 'wait_for_database', return_value=True) as wait:
        callback.artifacts_handler(artifact_dir)

    wait.assert_called_once()
    assert EventQuery.objects.filter(fqcn='ns.coll', collection_version='1.0.0').count() == 1
    fields = callback.get_delayed_update_fields()
    assert 'job_explanation' not in fields
    assert fields['ansible_version'] == '2.19' and callback.artifacts_processed


@pytest.mark.django_db
def test_artifacts_give_up_without_raising_and_say_so(artifact_dir):
    callback = RunnerCallback(model=Job)
    with failing_save(100), mock.patch.object(callback_module, 'wait_for_database', return_value=False):
        callback.artifacts_handler(artifact_dir)  # must not raise: the result of the job is known

    assert not EventQuery.objects.exists()
    fields = callback.get_delayed_update_fields()
    assert fields['job_explanation'] == DATABASE_UNAVAILABLE_AT_END
    # what does not need the database is still kept
    assert fields['ansible_version'] == '2.19' and 'installed_collections' in fields and callback.artifacts_processed


@pytest.mark.django_db
def test_artifacts_give_up_when_the_database_fails_again_after_waiting(artifact_dir):
    callback = RunnerCallback(model=Job)
    with failing_save(100), mock.patch.object(callback_module, 'wait_for_database', return_value=True):
        callback.artifacts_handler(artifact_dir)

    assert callback.get_delayed_update_fields()['job_explanation'] == DATABASE_UNAVAILABLE_AT_END


@pytest.mark.django_db
def test_artifacts_give_up_when_an_abort_signal_stops_the_wait(artifact_dir):
    callback = RunnerCallback(model=Job)
    with failing_save(100), mock.patch.object(callback_module, 'wait_for_database', side_effect=RuntimeError('abort signal')):
        callback.artifacts_handler(artifact_dir)

    assert callback.get_delayed_update_fields()['job_explanation'] == DATABASE_UNAVAILABLE_AT_END


@pytest.mark.django_db
def test_artifacts_that_are_already_saved_are_not_an_error(artifact_dir):
    EventQuery.objects.create(fqcn='ns.coll', collection_version='1.0.0', event_query={'q': 0})
    callback = RunnerCallback(model=Job)
    callback.artifacts_handler(artifact_dir)

    assert EventQuery.objects.get(fqcn='ns.coll').event_query == {'q': 0}
    assert 'job_explanation' not in callback.get_delayed_update_fields()


@pytest.mark.django_db
@pytest.mark.parametrize('error', [OperationalError('connection refused'), InterfaceError('connection already closed')])
def test_database_error_in_the_run_ends_the_job_as_error_with_an_explanation(jt_linked, mocker, mock_me, error):
    from awx.main.tasks.jobs import RunJob

    job = jt_linked.create_unified_job()
    job.status = 'running'
    job.save()
    Job.objects.filter(pk=job.pk).update(started=None)  # as dispatch_waiting_jobs hands it over: running, not started yet
    mocker.patch.object(RunJob, 'pre_run_hook', side_effect=error)

    with pytest.raises(Exception):
        RunJob().run(job.id)

    job.refresh_from_db()
    assert job.status == 'error'  # never successful: what the run still needed from the database is unknown
    assert job.job_explanation == DATABASE_UNAVAILABLE_AT_END
    assert type(error).__name__ in job.result_traceback
