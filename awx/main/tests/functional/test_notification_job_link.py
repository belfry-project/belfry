"""A notification made for a job is linked to it when it is made, so the sweeper does not have to know the job."""

from unittest import mock

import pytest

from awx.main.models import Job, Notification, NotificationTemplate


@pytest.fixture
def destination(organization):
    return NotificationTemplate.objects.create(
        name='a',
        organization=organization,
        notification_type='webhook',
        notification_configuration=dict(url='http://example.org', http_method='POST', username='', password='', headers={}),
    )


@pytest.mark.django_db
def test_notification_made_for_a_job_is_linked_even_when_the_task_never_starts(
    organization, job_template, inventory, project, destination, django_capture_on_commit_callbacks
):
    nt = destination
    job = Job.objects.create(job_template=job_template, inventory=inventory, project=project, name='the job')
    with mock.patch.object(Job, 'get_notification_templates', return_value={'started': [nt]}):
        with mock.patch('awx.main.tasks.system.send_notifications') as send_notifications:
            send_notifications.delay.side_effect = RuntimeError('the message is lost')
            with django_capture_on_commit_callbacks(execute=True):
                job.send_notification_templates('running')
    notification = Notification.objects.get()
    assert notification.status == 'pending'
    assert list(job.notifications.all()) == [notification]
