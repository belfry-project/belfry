"""A job whose database goes away while it finishes still ends with a final status.

The scenarios come from a cluster whose database was unreachable for 8 minutes while jobs ran. The
final status update gave up after 40 seconds, never opened a new connection and released the job's
work unit. The job stayed running; cancel did nothing, because no task was left to cancel.

Time is faked: sleeping is patched out, so each retry costs no time and an outage is a number of
failed attempts (one attempt per 5 seconds).
"""

from unittest import mock

import pytest
from django.db import OperationalError
from django.db.models.query import QuerySet
from django.utils.timezone import now, timedelta

from awx.main.models import Job
from awx.main.tasks import jobs
from awx.main.tasks.callback import RunnerCallback
from awx.main.tasks.jobs import RunJob
from awx.main.tasks.system import adopt_job
from awx.main.tests.adoption_cluster import PEER, THIS, UNIT, adoption_env, configure, heartbeat, make_cluster, mesh, running_job
from awx.main.tests.fake_clock import FakeClock
from awx.main.tests.fake_receptor import FakeReceptorWork, FakeWorkUnit, make_events
from awx.main.utils import update_model as update_model_module
from awx.main.utils.update_model import update_model, wait_for_database

ATTEMPT_SECONDS = 5


@pytest.fixture(autouse=True)
def env(settings, tmp_path):
    configure(settings)
    settings.HADR_JOB_ADOPTION_TIMEOUT = 3600
    settings.DISPATCHER_DB_DOWNTIME_TOLERANCE = 40
    settings.DISPATCHER_DB_FINAL_UPDATE_TOLERANCE = 1800
    settings.JOB_ORPHAN_GRACE_SECONDS = 300
    with (
        adoption_env(settings, tmp_path),
        mock.patch.object(update_model_module.time, 'sleep'),
        mock.patch.object(update_model_module, 'signal_callback', return_value=False),
    ):
        yield


class Outage:
    """Makes the next `attempts` reads of a model fail as when the database is unreachable."""

    def __init__(self, attempts):
        self.remaining = attempts
        self.failures = 0
        real_get = QuerySet.get

        def get(queryset, *args, **kwargs):
            if self.remaining > 0:
                self.remaining -= 1
                self.failures += 1
                raise OperationalError('connection to server failed: Connection refused')
            return real_get(queryset, *args, **kwargs)

        self.patch = mock.patch.object(QuerySet, 'get', get)

    def __enter__(self):
        self.patch.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()


def seconds_to_attempts(seconds):
    return seconds // ATTEMPT_SECONDS


@pytest.fixture
def running(me_inst):
    return running_job(me_inst.hostname)  # the job's own task pod is not part of these tests


@pytest.mark.django_db
def test_update_after_a_short_outage_opens_a_new_connection_and_keeps_the_row_lock(running):
    with (
        Outage(3) as outage,
        mock.patch.object(update_model_module, 'drop_broken_connection') as reconnect,
        mock.patch.object(QuerySet, 'select_for_update', autospec=True, side_effect=lambda qs: qs) as lock,
    ):
        job = update_model(Job, running.pk, _max_attempts=8, select_for_update=True, status='successful')

    assert job.status == 'successful'
    assert outage.failures == 3
    assert reconnect.call_count == 3
    assert lock.call_count == 4  # the first attempt and every retry lock the row


@pytest.mark.django_db
def test_update_gives_up_when_the_outage_outlasts_the_retries(running):
    with Outage(100) as outage:
        with pytest.raises(OperationalError):
            update_model(Job, running.pk, _max_attempts=8, status='successful')

    assert outage.failures == 9
    running.refresh_from_db()
    assert running.status == 'running'


@pytest.mark.django_db
def test_update_retries_2000_times_without_recursing(running):
    with Outage(2000) as outage:
        job = update_model(Job, running.pk, _max_attempts=2000, status='successful')

    assert (job.status, outage.failures) == ('successful', 2000)


@pytest.mark.django_db
def test_final_status_survives_an_eight_minute_outage(running):
    callback = RunnerCallback(model=Job)
    with Outage(seconds_to_attempts(8 * 60)):
        job = jobs._finalize_job_run(Job, running.pk, callback, 'successful')

    assert job.status == 'successful'
    running.refresh_from_db()
    assert (running.status, running.emitted_events) == ('successful', 0)


@pytest.mark.django_db
def test_final_status_is_not_saved_after_the_final_tolerance_and_the_job_stays_running(running, settings):
    settings.DISPATCHER_DB_FINAL_UPDATE_TOLERANCE = 60
    with Outage(seconds_to_attempts(8 * 60)):
        with pytest.raises(OperationalError):
            jobs._finalize_job_run(Job, running.pk, RunnerCallback(model=Job), 'successful')

    running.refresh_from_db()
    assert running.status == 'running'


@pytest.mark.django_db
def test_wait_for_database_returns_when_the_database_answers():
    with mock.patch.object(update_model_module, 'drop_broken_connection'):
        assert wait_for_database(60) is True


@pytest.mark.django_db
def test_wait_for_database_gives_up_after_the_tolerance():
    with mock.patch.object(update_model_module.connection, 'cursor', side_effect=OperationalError('down')):
        assert wait_for_database(0) is False


def post_run_task(status_of_hook):
    task = RunJob()
    task.instance = mock.MagicMock()
    task.runner_callback = RunnerCallback(model=Job)
    task.post_run_hook = mock.Mock(side_effect=status_of_hook)
    return task


@pytest.mark.django_db
def test_post_run_hook_that_fails_on_the_database_runs_again_when_it_is_back():
    task = post_run_task([None])
    with mock.patch.object(jobs, 'wait_for_database', return_value=True):
        assert task._retry_post_run_hook_after_outage('successful') == 'successful'
    task.post_run_hook.assert_called_once()


@pytest.mark.django_db
def test_post_run_hook_after_an_outage_that_never_ends_does_not_report_success():
    task = post_run_task([])
    with mock.patch.object(jobs, 'wait_for_database', return_value=False):
        assert task._retry_post_run_hook_after_outage('successful') == 'error'
    assert 'uncertain' in task.runner_callback.get_delayed_update_fields()['job_explanation']


@pytest.mark.django_db
def test_post_run_hook_that_fails_again_does_not_report_success():
    task = post_run_task([OperationalError('down again')])
    with mock.patch.object(jobs, 'wait_for_database', return_value=True):
        assert task._retry_post_run_hook_after_outage('successful') == 'error'


@pytest.mark.django_db
def test_failed_job_stays_failed_after_a_post_run_outage():
    task = post_run_task([])
    with mock.patch.object(jobs, 'wait_for_database', return_value=False):
        assert task._retry_post_run_hook_after_outage('failed') == 'failed'


@pytest.mark.django_db
def test_work_unit_is_kept_when_the_final_status_cannot_be_saved(running):
    """The run ends, saving the status fails: the unit stays so that the next adoption can finish the job."""
    work = FakeReceptorWork({UNIT: FakeWorkUnit(make_events(10))})
    with mock.patch('awx.main.tasks.jobs._finalize_job_run', side_effect=OperationalError('down')):
        adopt_job(running.id, open_work=lambda: work)
    assert ('release', UNIT) not in work.calls
    adopt_job(running.id, open_work=lambda: work)
    running.refresh_from_db()
    assert running.status == 'successful'


@pytest.fixture
def lost_unit_job():
    """A job nothing tracks any more, whose work unit was released, that has been silent for ten minutes."""
    make_cluster(peer_seconds_since_seen=0)
    job = running_job(THIS)
    Job.objects.filter(pk=job.pk).update(started=now() - timedelta(minutes=10))
    job.refresh_from_db()
    return job


def adopt_after_heartbeat(job, clock=None, work=None):
    queued = heartbeat(job.controller_node, mesh(job.execution_node), running_task_ids=[])
    assert queued == [job.id]
    adopt_job(job.id, open_work=lambda: work or FakeReceptorWork(), clock=clock)


@pytest.mark.django_db
def test_job_with_a_lost_unit_ends_error_never_successful(lost_unit_job):
    adopt_after_heartbeat(lost_unit_job)

    lost_unit_job.refresh_from_db()
    assert lost_unit_job.status == 'error'
    assert 'result is unknown' in lost_unit_job.job_explanation


@pytest.mark.django_db
def test_job_with_a_lost_unit_waits_for_the_grace_period():
    make_cluster(peer_seconds_since_seen=0)
    job = running_job(THIS)  # started a minute ago
    adopt_after_heartbeat(job)

    job.refresh_from_db()
    assert job.status == 'running'
    adopt_job(job.id, open_work=lambda: FakeReceptorWork(), clock=FakeClock(now() + timedelta(seconds=300)))
    job.refresh_from_db()
    assert job.status == 'error'


@pytest.mark.django_db
def test_cancel_after_an_outage_ends_the_job_canceled(lost_unit_job):
    Job.objects.filter(pk=lost_unit_job.pk).update(cancel_flag=True)
    adopt_after_heartbeat(lost_unit_job)

    lost_unit_job.refresh_from_db()
    assert lost_unit_job.status == 'canceled'


@pytest.mark.django_db
def test_healthy_long_running_job_is_never_reaped():
    """The dispatcher still runs the job's task: the heartbeat leaves it alone, however long it runs."""
    make_cluster(peer_seconds_since_seen=0)
    job = running_job(THIS)
    Job.objects.filter(pk=job.pk).update(started=now() - timedelta(days=2))

    for _ in range(3):
        assert heartbeat(THIS, mesh(PEER, job.execution_node), running_task_ids=['job-task']) == []

    job.refresh_from_db()
    assert job.status == 'running'


@pytest.mark.django_db
def test_orphan_whose_unit_still_runs_is_not_reaped_however_long_it_is_quiet(lost_unit_job):
    work = FakeReceptorWork({UNIT: FakeWorkUnit(make_events(10), state='Running')})
    for _ in range(3):
        adopt_after_heartbeat(lost_unit_job, clock=FakeClock(now() + timedelta(minutes=30)), work=work)

    lost_unit_job.refresh_from_db()
    assert lost_unit_job.status == 'running'


@pytest.mark.django_db
def test_several_task_pods_each_end_only_their_own_stuck_jobs():
    make_cluster(peer_seconds_since_seen=0)
    stuck = running_job(THIS, task_id='gone-task', work_unit_id='unit-stuck')
    Job.objects.filter(pk=stuck.pk).update(started=now() - timedelta(minutes=10))
    own_healthy = running_job(THIS, task_id='own-task', work_unit_id='unit-own')
    peer_healthy = running_job(PEER, task_id='peer-task', work_unit_id='unit-peer')
    peer_stuck = running_job(PEER, task_id='peer-gone-task', work_unit_id='unit-peer-stuck')
    Job.objects.filter(pk=peer_stuck.pk).update(started=now() - timedelta(minutes=10))

    queued_here = heartbeat(THIS, mesh(PEER, 'receptor-1'), running_task_ids=['own-task'])
    queued_there = heartbeat(PEER, mesh(THIS, 'receptor-1'), running_task_ids=['peer-task'])

    assert queued_here == [stuck.id]
    assert queued_there == [peer_stuck.id]
    for job in (stuck, peer_stuck):
        adopt_job(job.id, open_work=lambda: FakeReceptorWork())
    for job in (stuck, own_healthy, peer_healthy, peer_stuck):
        job.refresh_from_db()
    assert [j.status for j in (stuck, own_healthy, peer_healthy, peer_stuck)] == ['error', 'running', 'running', 'error']
