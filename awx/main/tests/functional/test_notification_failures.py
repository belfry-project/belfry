"""A notification may fail, but it may never break the job, the workflow manager or another notification."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest
from django.db import DatabaseError, connection, transaction

from awx.api.versioning import reverse
from awx.main.models import (
    Job,
    JobHostSummary,
    Notification,
    NotificationTemplate,
    UnifiedJob,
    WorkflowApproval,
    WorkflowJobTemplate,
    WorkflowJobTemplateNode,
)
from awx.main.scheduler import WorkflowManager


@pytest.fixture
def two_templates(organization):
    def make(name, body):
        return NotificationTemplate.objects.create(
            name=name,
            organization=organization,
            notification_type='webhook',
            notification_configuration=dict(url='http://example.org', http_method='POST', username='', password='', headers={}),
            messages={'started': {'message': 'subject of {{ job.name }}', 'body': body}, 'success': None, 'error': None, 'workflow_approval': None},
        )

    return make


@pytest.fixture
def job(job_template, inventory, project):
    return Job.objects.create(job_template=job_template, inventory=inventory, project=project, name='the job')


def send_all(job, templates, django_capture_on_commit_callbacks):
    with mock.patch.object(Job, 'get_notification_templates', return_value={'started': templates}):
        with mock.patch('awx.main.tasks.system.send_notifications') as send_notifications:
            with django_capture_on_commit_callbacks(execute=True):
                job.send_notification_templates('running')
    return send_notifications


@pytest.mark.django_db
@pytest.mark.parametrize(
    'bad_body',
    [
        '{{ undefined_function() }}',  # UndefinedError: the error handler itself raised AttributeError
        "{{ 1 + 'a' }}",  # TypeError at render time: was not caught at all
        '{% if %}',  # TemplateSyntaxError
    ],
)
def test_bad_template_does_not_break_the_job_or_the_other_templates(job, two_templates, django_capture_on_commit_callbacks, bad_body):
    bad = two_templates('bad', bad_body)
    good = two_templates('good', 'body of {{ job.name }}')

    # does not raise
    send_all(job, [bad, good], django_capture_on_commit_callbacks)

    sent = {n.notification_template_id: n for n in Notification.objects.all()}
    assert set(sent) == {bad.id, good.id}, 'both templates produce a notification'
    assert 'body of the job' in sent[good.id].body
    # the receiver gets the default text, not an error text or a traceback
    for text in (sent[bad.id].body, sent[bad.id].subject):
        assert 'Traceback' not in text and 'jinja' not in text.lower() and 'File "' not in text
    assert 'the job' in sent[bad.id].body, 'the default body describes the job'
    assert sent[bad.id].subject == 'subject of the job', 'the message of the bad template was fine and stays'


@pytest.mark.django_db
def test_bad_template_is_logged(job, two_templates, django_capture_on_commit_callbacks, caplog):
    bad = two_templates('bad', "{{ 1 + 'a' }}")
    send_all(job, [bad], django_capture_on_commit_callbacks)
    assert any('could not be rendered' in r.getMessage() and 'TypeError' in r.getMessage() for r in caplog.records)


@pytest.mark.django_db
def test_database_error_for_one_template_leaves_the_transaction_usable(job, two_templates, django_capture_on_commit_callbacks):
    """On PostgreSQL a failed statement aborts the whole transaction, unless it ran in a savepoint."""
    first = two_templates('first', 'x')
    second = two_templates('second', 'body of {{ job.name }}')
    real = Job.build_notification_message

    def failing_for_first(self, nt, status):
        if nt.id == first.id:
            with transaction.atomic():
                transaction.set_rollback(True)  # what Django does inside a block when a statement failed
            raise DatabaseError('statement failed')
        return real(self, nt, status)

    assert transaction.get_connection().in_atomic_block
    with mock.patch.object(Job, 'build_notification_message', failing_for_first):
        # order of a set is not defined, so run both orders
        for order in ([first, second], [second, first]):
            Notification.objects.all().delete()
            send_all(job, order, django_capture_on_commit_callbacks)
            assert connection.needs_rollback is False
            assert list(Notification.objects.values_list('notification_template__name', flat=True)) == ['second']


class Recorder(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        self.server.received.append((self.path, json.loads(self.rfile.read(length)), self.headers.get('Authorization')))
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def grafana_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Recorder)
    server.received = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.django_db
@pytest.mark.parametrize('ids', [{}, {'dashboardId': '', 'panelId': ''}, {'dashboardId': 7, 'panelId': '3'}])
def test_grafana_template_made_through_the_api_can_send(post, admin_user, organization, grafana_server, settings, ids):
    """Only grafana_url and grafana_key are required, so the API stores no dashboardId or panelId when the client leaves them out.
    The backend did int(None) for that, which made every such notification fail."""
    settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.0/8']
    config = {'grafana_url': f'http://127.0.0.1:{grafana_server.server_port}', 'grafana_key': 'the-api-key', **ids}
    response = post(
        reverse('api:notification_template_list'),
        {'name': 'grafana', 'organization': organization.id, 'notification_type': 'grafana', 'notification_configuration': config},
        admin_user,
        expect=201,
    )
    nt = NotificationTemplate.objects.get(pk=response.data['id'])
    sent = nt.send('subject', json.dumps({'started': '2024-01-01T00:00:00+00:00', 'finished': '2024-01-01T00:01:00+00:00'}))
    assert sent == 1
    path, payload, auth = grafana_server.received[0]
    assert path == '/api/annotations'
    assert auth == 'Bearer the-api-key'
    assert payload['text'] == 'subject'
    assert payload.get('dashboardId') == (int(ids['dashboardId']) if ids.get('dashboardId') not in (None, '') else None)
    assert payload.get('panelId') == (int(ids['panelId']) if ids.get('panelId') not in (None, '') else None)


@pytest.mark.django_db
def test_grafana_for_a_job_that_never_started(post, admin_user, organization, grafana_server, settings):
    """A job that failed before it started has started=null: that was a TypeError in the date parser."""
    settings.NOTIFICATION_IP_ALLOW_LIST = ['127.0.0.0/8']
    config = {'grafana_url': f'http://127.0.0.1:{grafana_server.server_port}', 'grafana_key': 'k'}
    response = post(
        reverse('api:notification_template_list'),
        {'name': 'grafana', 'organization': organization.id, 'notification_type': 'grafana', 'notification_configuration': config},
        admin_user,
        expect=201,
    )
    nt = NotificationTemplate.objects.get(pk=response.data['id'])
    assert nt.send('subject', json.dumps({'started': None, 'finished': None})) == 1
    assert 'time' not in grafana_server.received[0][1]


@pytest.mark.django_db
def test_notification_data_does_not_wait_for_summaries_that_will_never_come(job):
    """A job that ran no play has no host summaries. The old loop checked a cached queryset and slept 5 seconds for every template."""
    with mock.patch('awx.main.models.jobs.time.sleep') as sleep:
        job.status = 'failed'
        assert job.notification_data()['hosts'] == {}
    sleep.assert_not_called()


@pytest.mark.django_db
def test_notification_data_waits_for_a_late_summary_and_stops_when_it_arrives(job, host):
    job.status = 'successful'
    Job.objects.filter(pk=job.pk).update(host_status_counts={'ok': 1})

    def summary_arrives(seconds):
        JobHostSummary.objects.create(job=job, host=host, host_name=host.name, ok=1, processed=1)

    with mock.patch('awx.main.models.jobs.time.sleep', side_effect=summary_arrives) as sleep:
        data = job.notification_data()
    assert list(data['hosts']) == [host.name]
    assert data['hosts'][host.name]['ok'] == 1
    assert sleep.call_count == 1


@pytest.mark.django_db
def test_notification_data_wait_is_bounded(job):
    job.status = 'successful'
    Job.objects.filter(pk=job.pk).update(host_status_counts={'ok': 1})
    with mock.patch('awx.main.models.jobs.time.sleep') as sleep, mock.patch('awx.main.models.jobs.time.monotonic', side_effect=[0, 1, 2, 3, 4, 5, 6, 7]):
        assert job.notification_data()['hosts'] == {}
    assert 1 <= sleep.call_count <= 5


@pytest.fixture
def approval_workflow(organization):
    """Makes a running workflow with one approval node, with the given notification templates for approvals."""

    def make(name, templates):
        wfjt = WorkflowJobTemplate.objects.create(name=name, organization=organization)
        wfjt.notification_templates_approvals.add(*templates)
        node = WorkflowJobTemplateNode.objects.create(workflow_job_template=wfjt)
        node.create_approval_template(name='approve me', timeout=0)
        workflow = wfjt.create_unified_job()
        workflow.status = 'running'  # the task manager does this
        workflow.save()
        return workflow

    return make


BAD_APPROVAL = "{{ 1 // (1 if approval_status == 'approved' else 0) }}"  # fine in the check of the API, fails for `running`


def approval_template(organization, name, message):
    messages = {event: {'message': message, 'body': message} for event in ('running', 'approved', 'timed_out', 'denied')}
    return NotificationTemplate.objects.create(
        name=name,
        organization=organization,
        notification_type='webhook',
        notification_configuration=dict(url='http://example.org', http_method='POST', username='', password='', headers={}),
        messages={'started': None, 'success': None, 'error': None, 'workflow_approval': messages},
    )


@pytest.mark.django_db
def test_bad_approval_template_does_not_stop_the_workflow_manager(organization, admin_user, approval_workflow, django_capture_on_commit_callbacks):
    bad = approval_template(organization, 'bad', BAD_APPROVAL)
    good = approval_template(organization, 'good', 'state {{ approval_status }}')
    first = approval_workflow('first', [bad, good])
    second = approval_workflow('second', [good])

    with mock.patch('awx.main.tasks.system.send_notifications'), mock.patch.object(UnifiedJob, 'websocket_emit_status'):
        with django_capture_on_commit_callbacks(execute=True):
            for _ in range(3):
                WorkflowManager().schedule()

        approvals = WorkflowApproval.objects.all()
        assert sorted(a.unified_job_node.workflow_job_id for a in approvals) == sorted([first.id, second.id]), 'every workflow has its approval, once'
        assert {a.status for a in approvals} == {'pending'}
        assert Notification.objects.filter(notification_template=good, subject='state running').count() == 2
        # the receiver gets the default text (a webhook has one for the body only)
        sent = Notification.objects.get(notification_template=bad)
        assert 'approve me' in sent.body and 'ZeroDivision' not in sent.subject + sent.body

        # and the approval can be answered, also when the template fails for that answer
        approval = next(a for a in approvals if a.unified_job_node.workflow_job_id == first.id)
        with mock.patch('awx.main.models.workflow.ScheduleWorkflowManager'):
            with django_capture_on_commit_callbacks(execute=True):
                approval.deny()
    assert WorkflowApproval.objects.get(pk=approval.pk).status == 'failed'
    assert Notification.objects.filter(notification_template=bad).count() == 2


@pytest.mark.django_db
def test_error_while_preparing_an_approval_notification_is_only_logged(organization, approval_workflow, django_capture_on_commit_callbacks, caplog):
    workflow = approval_workflow('first', [approval_template(organization, 'good', 'state {{ approval_status }}')])

    def broken(self, nt, approval_status):
        with connection.cursor() as cursor:
            cursor.execute('SELECT * FROM no_such_table')

    with mock.patch.object(WorkflowApproval, 'build_approval_notification_message', broken):
        for _ in range(3):
            WorkflowManager().schedule()
    assert WorkflowApproval.objects.count() == 1
    workflow.refresh_from_db()
    assert workflow.status == 'running'
    assert any('Could not prepare notification template' in r.getMessage() for r in caplog.records)
