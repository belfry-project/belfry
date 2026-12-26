"""A job that is running but never started, and a start message that arrives twice, late or after the job was finished."""

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

import pytest
from django.db import connection
from django.utils.timezone import now

from awx.main.models import Job, JobTemplate, WorkflowJob
from awx.main.tasks import system
from awx.main.tasks.jobs import RunJob, dispatch_waiting_jobs
from awx.main.tasks.system import _fail_jobs_that_never_started

NODE = SimpleNamespace(hostname='node-a')


class FakeCache(dict):
    """The cache of the heartbeat (Redis in production)."""

    def get(self, key, default=None):
        return super().get(key, default)

    def set(self, key, value, timeout=None):
        self[key] = value

    def delete(self, key):
        self.pop(key, None)


@pytest.fixture
def cache():
    fake = FakeCache()
    with mock.patch.object(system, 'cache', fake):
        yield fake


@pytest.fixture
def jt(inventory, project):
    return JobTemplate.objects.create(name='jt', inventory=inventory, project=project, playbook='helloworld.yml')


def handed_over_job(jt, minutes_ago=15, node='node-a', task_id='task-1', status='running'):
    job = jt.create_unified_job()
    Job.objects.filter(pk=job.pk).update(
        status=status, controller_node=node, celery_task_id=task_id, started=None, modified=now() - timedelta(minutes=minutes_ago)
    )
    return job


def beat(active=(), ref_time=None):
    _fail_jobs_that_never_started(NODE, list(active), ref_time or now())


@pytest.mark.django_db
def test_job_missing_in_two_heartbeats_in_a_row_is_failed(jt, cache):
    job = handed_over_job(jt)
    beat()
    job.refresh_from_db()
    assert job.status == 'running'  # seen once: not yet
    beat()
    job.refresh_from_db()
    assert job.status == 'failed'
    assert 'never started' in job.job_explanation and 'launched again' in job.job_explanation
    assert job.finished is not None


@pytest.mark.django_db
def test_job_that_the_dispatcher_knows_is_never_touched(jt, cache):
    job = handed_over_job(jt, task_id='slow-task')
    for _ in range(3):
        beat(active=['slow-task'])  # queued behind other work, blocked or delayed
    job.refresh_from_db()
    assert job.status == 'running'


@pytest.mark.django_db
def test_job_that_shows_up_between_two_sightings_is_not_failed(jt, cache):
    job = handed_over_job(jt)
    beat()
    beat(active=['task-1'])
    beat()  # missing again, but the sightings in a row started over
    job.refresh_from_db()
    assert job.status == 'running'


@pytest.mark.django_db
@pytest.mark.parametrize(
    'changes',
    [
        {'minutes_ago': 5},  # handed over less than ten minutes ago
        {'node': 'node-b'},  # not a job of this node
        {'status': 'successful'},
        {'status': 'waiting'},
    ],
)
def test_other_jobs_are_not_touched(jt, cache, changes):
    job = handed_over_job(jt, **changes)
    beat()
    beat()
    job.refresh_from_db()
    assert job.status == changes.get('status', 'running')


@pytest.mark.django_db
def test_started_job_and_workflow_job_are_not_touched(jt, cache):
    started = handed_over_job(jt)
    Job.objects.filter(pk=started.pk).update(started=now() - timedelta(minutes=12))
    workflow = WorkflowJob.objects.create(name='wf', status='running', controller_node='node-a')
    WorkflowJob.objects.filter(pk=workflow.pk).update(started=None, modified=now() - timedelta(minutes=30))
    beat()
    beat()
    started.refresh_from_db()
    workflow.refresh_from_db()
    assert started.status == 'running' and workflow.status == 'running'


@pytest.mark.django_db
def test_nothing_is_failed_when_the_first_sighting_cannot_be_remembered(jt):
    job = handed_over_job(jt)
    broken = mock.Mock()
    broken.get.return_value = None  # the cache does not work: Redis is down
    with mock.patch.object(system, 'cache', broken):
        beat()
        beat()
    job.refresh_from_db()
    assert job.status == 'running'


@pytest.mark.django_db
def test_dispatch_sets_modified_to_the_moment_of_hand_over(jt):
    job = jt.create_unified_job()
    Job.objects.filter(pk=job.pk).update(status='waiting', controller_node='node-a', celery_task_id='t', modified=now() - timedelta(hours=1))
    binder = mock.Mock()
    with mock.patch('awx.main.tasks.jobs.settings.CLUSTER_HOST_ID', 'node-a'):
        dispatch_waiting_jobs(binder)
    job.refresh_from_db()
    assert job.status == 'running' and job.started is None
    assert now() - job.modified < timedelta(minutes=1)


def run_job(job):
    """Start the job as the dispatcher does; the work after the claim stops at once."""
    with (
        mock.patch.object(RunJob, 'build_private_data_dir', side_effect=RuntimeError('stop after the claim')) as work,
        mock.patch.object(Job, 'websocket_emit_status'),
    ):
        try:
            RunJob().run(job.pk)
        except Exception:
            pass
    return work.call_count


@pytest.mark.django_db
@pytest.mark.parametrize('status', ['running', 'waiting'])
def test_normal_start_claims_the_job_and_runs_it(jt, status):
    job = handed_over_job(jt, minutes_ago=0, status=status)
    assert run_job(job) == 1
    job.refresh_from_db()
    assert job.started is not None


@pytest.mark.django_db
def test_message_that_arrives_twice_runs_the_job_once(jt):
    job = handed_over_job(jt, minutes_ago=0)
    assert run_job(job) == 1
    assert run_job(job) == 0


@pytest.mark.django_db
@pytest.mark.parametrize('status', ['failed', 'canceled', 'successful', 'error', 'pending'])
def test_message_for_a_job_that_is_not_claimable_runs_nothing_and_changes_nothing(jt, status):
    job = handed_over_job(jt, minutes_ago=0, status=status)
    before = Job.objects.filter(pk=job.pk).values().get()
    assert run_job(job) == 0
    assert Job.objects.filter(pk=job.pk).values().get() == before


@pytest.mark.django_db
def test_late_message_does_not_run_a_job_that_was_failed_for_never_starting(jt, cache):
    job = handed_over_job(jt)
    beat()
    beat()
    assert run_job(job) == 0
    job.refresh_from_db()
    assert job.status == 'failed' and job.started is None


@pytest.mark.django_db
def test_claim_is_one_conditional_update(jt):
    job = handed_over_job(jt, minutes_ago=0)
    statements = []

    def record(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with mock.patch.object(RunJob, 'build_private_data_dir', side_effect=RuntimeError('stop')), mock.patch.object(Job, 'websocket_emit_status'):
        with connection.execute_wrapper(record):
            try:
                RunJob().run(job.pk)
            except Exception:
                pass
    claim = [sql for sql in statements if sql.startswith('UPDATE') and 'started" IS NULL' in sql]
    assert len(claim) == 1


@pytest.mark.django_db
def test_dispatcher_stop_is_not_swallowed_by_the_heartbeat_step(jt, cache):
    from dispatcherd.worker.exceptions import DispatcherCancel

    job = handed_over_job(jt)
    beat()  # first sighting
    with mock.patch('awx.main.tasks.jobs._fail_undispatchable_job', side_effect=DispatcherCancel('time limit')):
        with pytest.raises(DispatcherCancel):
            beat()
    job.refresh_from_db()
    assert job.status == 'running'
