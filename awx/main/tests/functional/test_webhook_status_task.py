"""The status post to the git server is a task of its own, not part of the manager lock, a transaction or a web request."""

import json
from unittest import mock

import pytest

from awx.main.models import Credential, CredentialType
from awx.main.tasks.system import send_webhook_status

STATUS_API = 'https://git.example.invalid/api/statuses/abc123'


@pytest.fixture
def webhook_job(job_template_factory):
    jt = job_template_factory('jt', organization='org1', project='proj', inventory='inv').job_template
    cred_type = CredentialType.objects.filter(namespace='github_token').first()
    if cred_type is None:  # the types only exist already when the database was made with migrations
        cred_type = CredentialType.defaults['github_token']()
        cred_type.save()
    cred = Credential.objects.create(credential_type=cred_type, name='webhook-cred', inputs={'token': 'synthetic-token'})
    job = jt.create_unified_job(
        _eager_fields=dict(webhook_service='github', webhook_credential=cred, extra_vars=json.dumps({'awx_webhook_status_api': STATUS_API}))
    )
    return job


@pytest.mark.django_db
def test_status_change_does_not_post_inside_the_caller(webhook_job, django_capture_on_commit_callbacks):
    with mock.patch('awx.main.models.mixins.requests.post') as post, mock.patch('awx.main.tasks.system.send_webhook_status.delay') as delay:
        with mock.patch('awx.main.models.unified_jobs.UnifiedJob._websocket_emit_status'):
            with django_capture_on_commit_callbacks(execute=True):
                webhook_job.websocket_emit_status('running')
    assert post.call_count == 0  # used to post here, inside the lock of the task manager or the web request
    delay.assert_called_once_with(webhook_job.pk, 'running')


@pytest.mark.django_db
def test_job_without_webhook_credential_queues_nothing(job_template_factory, django_capture_on_commit_callbacks):
    job = job_template_factory('jt', organization='org1', project='proj', inventory='inv').job_template.create_unified_job()
    with mock.patch('awx.main.tasks.system.send_webhook_status.delay') as delay:
        with mock.patch('awx.main.models.unified_jobs.UnifiedJob._websocket_emit_status'):
            with django_capture_on_commit_callbacks(execute=True):
                job.websocket_emit_status('running')
    assert delay.call_count == 0


@pytest.mark.django_db
def test_queue_failure_does_not_affect_the_job(webhook_job, django_capture_on_commit_callbacks):
    with mock.patch('awx.main.tasks.system.send_webhook_status.delay', side_effect=RuntimeError('broker down')):
        with mock.patch('awx.main.models.unified_jobs.UnifiedJob._websocket_emit_status'):
            with django_capture_on_commit_callbacks(execute=True):
                webhook_job.websocket_emit_status('running')  # does not raise


@pytest.mark.django_db
def test_task_posts_status_with_short_timeout(webhook_job):
    webhook_job.status = 'successful'
    webhook_job.save(update_fields=['status'])
    with mock.patch('awx.main.models.mixins.requests.post') as post:
        post.return_value.status_code = 201
        send_webhook_status(webhook_job.pk, 'successful')
    assert post.call_count == 1
    args, kwargs = post.call_args
    assert args[0] == STATUS_API
    assert json.loads(kwargs['data'])['state'] == 'success'
    assert kwargs['headers']['Authorization'] == 'token synthetic-token'
    assert kwargs['timeout'] <= 10


@pytest.mark.django_db
def test_lost_post_does_not_affect_the_job(webhook_job):
    webhook_job.status = 'successful'
    webhook_job.save(update_fields=['status'])
    with mock.patch('awx.main.models.mixins.requests.post', side_effect=OSError('network down')):
        send_webhook_status(webhook_job.pk, 'successful')
    webhook_job.refresh_from_db()
    assert webhook_job.status == 'successful'


@pytest.mark.django_db
@pytest.mark.parametrize(
    'job_status, posted_status, expect_post',
    [
        ('pending', 'pending', True),
        ('running', 'pending', False),  # the job has moved on: the later status is posted by its own task
        ('successful', 'pending', False),
        ('successful', 'running', False),
        ('failed', 'failed', True),
        ('canceled', 'canceled', True),
    ],
)
def test_order_pending_running_final(webhook_job, job_status, posted_status, expect_post):
    webhook_job.status = job_status
    webhook_job.save(update_fields=['status'])
    with mock.patch('awx.main.models.mixins.requests.post') as post:
        post.return_value.status_code = 201
        send_webhook_status(webhook_job.pk, posted_status)
    assert (post.call_count == 1) is expect_post


@pytest.mark.django_db
def test_deleted_job_is_ignored():
    with mock.patch('awx.main.models.mixins.requests.post') as post:
        send_webhook_status(999999, 'running')
    assert post.call_count == 0
