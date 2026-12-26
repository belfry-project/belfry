"""One job or workflow node that cannot be processed must not stop all the others."""

from unittest import mock

import pytest
from django.conf import settings
from django.db import connection, IntegrityError, OperationalError, InterfaceError, ProgrammingError
from dispatcherd.worker.exceptions import DispatcherCancel

from awx.main.models import Job, JobTemplate, WorkflowJob, WorkflowJobTemplate
from awx.main.scheduler import TaskManager, WorkflowManager
from awx.main.tasks.jobs import dispatch_waiting_jobs
from awx.main.utils import encrypt_field

from . import create_job

NO_SCHEDULE = mock.patch('awx.main.utils.common.ScheduleManager._schedule')
NO_WEBSOCKET = mock.patch('awx.main.models.unified_jobs.UnifiedJob.websocket_emit_status')


def permanent_database_error():
    """A real error of the database that breaks the transaction. SQLite calls it an OperationalError, PostgreSQL a ProgrammingError."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('select * from table_that_does_not_exist')
    except OperationalError as exc:
        raise ProgrammingError(str(exc)) from exc


def make_unreadable(job):
    """start_args that were saved with another SECRET_KEY, as after a restore"""
    job.start_args = '{}'
    job.start_args = encrypt_field(job, field_name='start_args', secret_key='another-secret-key')
    job.save(update_fields=['start_args'])


@pytest.fixture
def ask_password_jt(job_template_factory):
    objects = job_template_factory('jt', organization='org1', project='proj', inventory='inv', credential='cred')
    jt = objects.job_template
    jt.allow_simultaneous = True
    jt.save()
    cred = jt.credentials.first()
    cred.inputs['password'] = 'ASK'
    cred.save()
    return jt


@pytest.fixture
def plain_jt(job_template_factory):
    objects = job_template_factory('jt', organization='org1', project='proj', inventory='inv', credential='cred')
    jt = objects.job_template
    jt.allow_simultaneous = True
    jt.save()
    return jt


@pytest.mark.django_db
def test_pending_job_with_unreadable_start_args_fails_alone(controlplane_instance_group, hybrid_instance, ask_password_jt):
    bad, good = create_job(ask_password_jt), create_job(ask_password_jt)
    make_unreadable(bad)
    with NO_SCHEDULE, NO_WEBSOCKET:
        TaskManager().schedule()  # used to raise InvalidToken, again at every cycle
        TaskManager().schedule()
    bad.refresh_from_db()
    assert bad.status == 'failed'
    assert 'cannot be decrypted' in bad.job_explanation
    # the other job is not held back by the broken one
    good.refresh_from_db()
    assert good.status == 'waiting'


@pytest.mark.django_db
def test_pending_job_without_passwords_starts_when_start_args_unreadable(controlplane_instance_group, hybrid_instance, plain_jt):
    bad, good = create_job(plain_jt), create_job(plain_jt)
    make_unreadable(bad)
    with NO_SCHEDULE, NO_WEBSOCKET:
        TaskManager().schedule()
    for j in (bad, good):
        j.refresh_from_db()
        assert j.status == 'waiting'


@pytest.mark.django_db
def test_dispatch_waiting_jobs_one_unreadable_job(ask_password_jt):
    jobs = [create_job(ask_password_jt) for _ in range(4)]
    for j in jobs:
        j.status = 'waiting'
        j.controller_node = settings.CLUSTER_HOST_ID
        j.celery_task_id = 'uuid-%d' % j.pk
        j.save()
    make_unreadable(jobs[1])
    binder = mock.MagicMock()
    with NO_SCHEDULE, NO_WEBSOCKET:
        dispatch_waiting_jobs(binder)
    for j in jobs:
        j.refresh_from_db()
    assert [j.status for j in jobs] == ['running', 'failed', 'running', 'running']
    assert 'cannot be decrypted' in jobs[1].job_explanation
    assert jobs[1].finished is not None
    assert binder.control.call_count == 3


@pytest.mark.django_db
def test_dispatch_waiting_jobs_unreadable_job_without_passwords_runs(plain_jt):
    j = create_job(plain_jt)
    j.status = 'waiting'
    j.controller_node = settings.CLUSTER_HOST_ID
    j.celery_task_id = 'uuid-1'
    j.save()
    make_unreadable(j)
    binder = mock.MagicMock()
    dispatch_waiting_jobs(binder)
    j.refresh_from_db()
    assert j.status == 'running'
    assert binder.control.call_count == 1


@pytest.mark.django_db
def test_dispatch_waiting_jobs_other_error_and_database_error(plain_jt):
    jobs = [create_job(plain_jt) for _ in range(3)]
    for j in jobs:
        j.status = 'waiting'
        j.controller_node = settings.CLUSTER_HOST_ID
        j.celery_task_id = 'uuid-%d' % j.pk
        j.save()

    def control(name, data):
        if data['args'] == [jobs[0].pk]:
            raise RuntimeError('broken')
        if data['args'] == [jobs[1].pk]:
            permanent_database_error()  # a database error needs a savepoint

    binder = mock.MagicMock()
    binder.control.side_effect = control
    with NO_SCHEDULE, NO_WEBSOCKET:
        dispatch_waiting_jobs(binder)
    for j in jobs:
        j.refresh_from_db()
    assert [j.status for j in jobs] == ['failed', 'failed', 'running']


@pytest.mark.django_db
@pytest.mark.parametrize('error', [DispatcherCancel('time limit'), OperationalError('deadlock detected'), InterfaceError('connection already closed')])
def test_dispatch_waiting_jobs_not_the_jobs_fault_goes_up(plain_jt, error):
    """The dispatcher stopping the task or a temporary database error is no reason to fail a job: it stays waiting for the next cycle."""
    job = create_job(plain_jt)
    job.status = 'waiting'
    job.controller_node = settings.CLUSTER_HOST_ID
    job.celery_task_id = 'uuid-1'
    job.save()
    binder = mock.MagicMock()
    binder.control.side_effect = error
    with NO_SCHEDULE, NO_WEBSOCKET:
        with pytest.raises(type(error)):
            dispatch_waiting_jobs(binder)
    job.refresh_from_db()
    assert job.status == 'waiting'


@pytest.mark.django_db
@pytest.mark.parametrize('error', [IntegrityError('duplicate key'), ValueError('bad value')])
def test_dispatch_waiting_jobs_permanent_error_fails_the_job(plain_jt, error):
    job = create_job(plain_jt)
    job.status = 'waiting'
    job.controller_node = settings.CLUSTER_HOST_ID
    job.celery_task_id = 'uuid-1'
    job.save()
    binder = mock.MagicMock()
    binder.control.side_effect = error
    with NO_SCHEDULE, NO_WEBSOCKET:
        dispatch_waiting_jobs(binder)
    job.refresh_from_db()
    assert job.status == 'failed'


@pytest.fixture
def two_workflows(controlplane_instance_group, hybrid_instance, inventory, project):
    jt = JobTemplate.objects.create(name='jt', inventory=inventory, project=project, playbook='helloworld.yml', allow_simultaneous=True)
    workflows = []
    for name in ('wf-bad', 'wf-good'):
        wfjt = WorkflowJobTemplate.objects.create(name=name)
        wfjt.workflow_nodes.create(unified_job_template=jt)
        wfjt.workflow_nodes.create(unified_job_template=jt)  # a second root node
        workflows.append(wfjt)
    return jt, workflows


@pytest.mark.django_db
@pytest.mark.parametrize('error', ['invalid_token', 'database_error'])
def test_workflow_node_error_fails_only_that_node(two_workflows, error):
    from cryptography.fernet import InvalidToken

    jt, (wfjt_bad, wfjt_good) = two_workflows
    with NO_SCHEDULE, NO_WEBSOCKET:
        wj_bad, wj_good = wfjt_bad.create_unified_job(), wfjt_good.create_unified_job()
        for wj in (wj_bad, wj_good):
            wj.signal_start()
        TaskManager().schedule()
        wj_bad.refresh_from_db()
        bad_node = wj_bad.workflow_nodes.order_by('id').first()
        original = type(bad_node).get_job_kwargs

        def get_job_kwargs(self):
            if self.pk == bad_node.pk:
                if error == 'invalid_token':
                    raise InvalidToken()
                permanent_database_error()
            return original(self)

        with mock.patch.object(type(bad_node), 'get_job_kwargs', get_job_kwargs):
            WorkflowManager().schedule()
            WorkflowManager().schedule()  # the broken node is not tried again
        bad_node.refresh_from_db()
        assert bad_node.job is not None and bad_node.job.status == 'failed'
        assert 'could not be created' in bad_node.job.job_explanation
        # every other node of both workflows got its job
        assert Job.objects.filter(unified_job_node__workflow_job__in=[wj_bad, wj_good]).count() == 4
        assert wj_good.workflow_nodes.filter(job__isnull=False).count() == 2
        assert wj_bad.workflow_nodes.filter(job__isnull=False).count() == 2
        # finish the healthy jobs: the broken node has no error handling path, so the workflow fails in the normal way
        Job.objects.filter(unified_job_node__workflow_job__in=[wj_bad, wj_good]).exclude(pk=bad_node.job_id).update(status='successful')
        WorkflowManager().schedule()
    wj_bad.refresh_from_db()
    wj_good.refresh_from_db()
    assert wj_bad.status == 'failed'
    assert wj_good.status == 'successful'


@pytest.mark.django_db
def test_cancelled_workflow_asks_task_manager_only_for_unprocessed_jobs(controlplane_instance_group, hybrid_instance, inventory, project):
    jt = JobTemplate.objects.create(name='jt', inventory=inventory, project=project, playbook='helloworld.yml', allow_simultaneous=True)
    wfjt = WorkflowJobTemplate.objects.create(name='wf')
    wfjt.workflow_nodes.create(unified_job_template=jt)
    calls = []

    def fake_schedule(self):
        calls.append(self.manager.__name__)

    with mock.patch('awx.main.utils.common.ScheduleManager._schedule', fake_schedule), NO_WEBSOCKET:
        wj = wfjt.create_unified_job()
        wj.signal_start()
        TaskManager().schedule()
        WorkflowManager().schedule()
        node_job = Job.objects.get(unified_job_node__workflow_job=wj)
        node_job.status = 'running'
        node_job.execution_node = node_job.controller_node = 'hybrid-1'
        node_job.save()
        WorkflowJob.objects.filter(pk=wj.pk).update(cancel_flag=True)

        # the node job is running: the dispatcher cancels it, the task manager has nothing to do
        calls.clear()
        WorkflowManager().schedule()
        assert 'task_manager' not in calls

        # the node job is pending: the task manager must cancel it
        Job.objects.filter(pk=node_job.pk).update(status='pending')
        calls.clear()
        WorkflowManager().schedule()
        assert 'task_manager' in calls

        # the two managers do not call each other endlessly
        nxt, hops = "task_manager", 0
        for _ in range(20):
            calls.clear()
            (WorkflowManager if nxt == 'workflow_manager' else TaskManager)().schedule()
            if nxt == 'task_manager' and 'workflow_manager' in calls:
                nxt = 'workflow_manager'
            elif nxt == 'workflow_manager' and 'task_manager' in calls:
                nxt = 'task_manager'
            else:
                break
            hops += 1
    assert hops < 5
    wj.refresh_from_db()
    assert wj.status == 'canceled'


def _start_workflow_with_bad_last_node(jt, wfjt):
    wj = wfjt.create_unified_job()
    wj.signal_start()
    TaskManager().schedule()
    wj.refresh_from_db()
    return wj, list(wj.workflow_nodes.order_by('id'))


@pytest.mark.django_db
@pytest.mark.parametrize('error', [DispatcherCancel('time limit'), OperationalError('deadlock detected'), InterfaceError('connection already closed')])
def test_workflow_node_not_the_nodes_fault_goes_up(two_workflows, error):
    jt, (wfjt, _) = two_workflows
    with NO_SCHEDULE, NO_WEBSOCKET:
        wj, nodes = _start_workflow_with_bad_last_node(jt, wfjt)
        node_type = type(nodes[0])

        def get_job_kwargs(self):
            raise error

        with mock.patch.object(node_type, 'get_job_kwargs', get_job_kwargs), mock.patch.object(WorkflowManager, '_fail_node_without_job') as fail_node:
            with pytest.raises(type(error)):
                WorkflowManager().schedule()
    # nothing is marked as failed; the node has no job and the next cycle tries again
    assert fail_node.call_count == 0


@pytest.mark.django_db
@pytest.mark.parametrize('error', [ValueError('bad value'), IntegrityError('duplicate key')])
def test_workflow_node_permanent_error_fails_the_node(two_workflows, error):
    jt, (wfjt, _) = two_workflows
    with NO_SCHEDULE, NO_WEBSOCKET:
        wj, nodes = _start_workflow_with_bad_last_node(jt, wfjt)
        node_type = type(nodes[0])
        with mock.patch.object(node_type, 'get_job_kwargs', side_effect=error):
            WorkflowManager().schedule()
    assert all(n.job.status == 'failed' for n in wj.workflow_nodes.select_related('job'))


@pytest.mark.django_db
def test_workflow_node_with_password_answer_of_another_key(controlplane_instance_group, hybrid_instance, inventory, project):
    """A real survey password answer that cannot be decrypted (restore with another SECRET_KEY); nothing is mocked."""
    from awx.main.utils.encryption import encrypt_value, get_encryption_key

    jt = JobTemplate.objects.create(
        name='jt-survey',
        inventory=inventory,
        project=project,
        playbook='helloworld.yml',
        allow_simultaneous=True,
        survey_enabled=True,
        survey_spec={
            'name': '',
            'description': '',
            'spec': [{'type': 'password', 'question_name': 'pw', 'question_description': '', 'variable': 'pw', 'required': False, 'default': ''}],
        },
    )
    wfjt = WorkflowJobTemplate.objects.create(name='wf-pw')
    wfjt.workflow_nodes.create(unified_job_template=jt)
    wfjt.workflow_nodes.create(unified_job_template=jt)
    with NO_SCHEDULE, NO_WEBSOCKET:
        wj = wfjt.create_unified_job()
        wj.signal_start()
        TaskManager().schedule()
        job_node = wj.workflow_nodes.get(unified_job_template=jt, pk=wj.workflow_nodes.order_by('id').first().pk)
        job_node.extra_data = {'pw': encrypt_value(get_encryption_key('value', pk=None, secret_key='another-secret-key'), 'secret')}
        job_node.survey_passwords = {'pw': '$encrypted$'}
        job_node.save()
        WorkflowManager().schedule()
        WorkflowManager().schedule()
    job_node.refresh_from_db()
    assert job_node.job.status == 'failed'
    assert 'could not be created' in job_node.job.job_explanation
    assert wj.workflow_nodes.exclude(pk=job_node.pk).get().job is not None  # the other node got its job


@pytest.mark.django_db
def test_workflow_fallback_cancels_the_jobs_already_started(two_workflows):
    """When even the failed node cannot be recorded, the workflow fails and no job runs on in it."""
    jt, (wfjt, _) = two_workflows
    with NO_SCHEDULE, NO_WEBSOCKET:
        wj, nodes = _start_workflow_with_bad_last_node(jt, wfjt)
        node_type = type(nodes[0])
        original_get = node_type.get_job_kwargs
        original_create = JobTemplate.create_unified_job
        state = {'broken': False}

        def get_job_kwargs(self):
            if self.pk == nodes[-1].pk:
                state['broken'] = True
                raise ValueError('bad value')
            return original_get(self)

        def create_unified_job(self, **kwargs):
            if state['broken']:
                raise ValueError('cannot make the failed job either')
            return original_create(self, **kwargs)

        with mock.patch.object(node_type, 'get_job_kwargs', get_job_kwargs), mock.patch.object(JobTemplate, 'create_unified_job', create_unified_job):
            WorkflowManager().schedule()
    wj.refresh_from_db()
    assert wj.status == 'failed'
    started = Job.objects.filter(unified_job_node__workflow_job=wj)
    assert started.count() == 1
    assert started.get().cancel_flag is True
    assert not wj.workflow_nodes.filter(do_not_run=False, job__isnull=True).exists()
