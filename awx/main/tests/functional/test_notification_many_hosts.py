"""A job with very many hosts: the message lists a limited number of hosts, those that need attention first, and says how many were left out."""

import json

import pytest
from django.utils.timezone import now

from awx.main.models import Job, JobHostSummary, NotificationTemplate


@pytest.fixture
def job(job_template, inventory, project):
    return Job.objects.create(job_template=job_template, inventory=inventory, project=project, name='the job', status='successful')


@pytest.fixture
def summaries(job):
    def make(count, failed=(), dark=()):
        JobHostSummary.objects.bulk_create(
            [
                JobHostSummary(
                    job=job,
                    host_name=f'host{i:05d}',
                    ok=0 if i in failed else 1,
                    failures=1 if i in failed else 0,
                    failed=i in failed,
                    dark=1 if i in dark else 0,
                    processed=1,
                    created=now(),
                    modified=now(),
                )
                for i in range(count)
            ]
        )

    return make


@pytest.mark.django_db
def test_a_normal_job_is_not_changed(job, summaries, settings):
    summaries(40, failed={3})
    data = job.notification_data(block=0)
    assert len(data['hosts']) == 40 and 'hosts_left_out' not in data


@pytest.mark.django_db
def test_a_job_at_the_limit_is_not_changed(job, summaries, settings):
    settings.NOTIFICATION_MAX_HOSTS = 40
    summaries(40)
    data = job.notification_data(block=0)
    assert len(data['hosts']) == 40 and 'hosts_left_out' not in data


@pytest.mark.django_db
def test_a_job_over_the_limit_lists_the_hosts_that_need_attention_first_and_says_how_many_are_left_out(job, summaries, settings):
    settings.NOTIFICATION_MAX_HOSTS = 10
    summaries(100, failed={90, 95}, dark={99})
    data = job.notification_data(block=0)
    assert data['hosts_left_out'] == 90 and len(data['hosts']) == 10
    assert {'host00090', 'host00095', 'host00099'} <= set(data['hosts'])  # failed and unreachable hosts are in, although they come last by name
    assert sorted(data['hosts'])[:7] == [f'host{i:05d}' for i in range(7)]  # then the rest by name
    assert data['hosts']['host00090']['failed'] is True


@pytest.mark.django_db
def test_zero_means_no_limit(job, summaries, settings):
    settings.NOTIFICATION_MAX_HOSTS = 0
    summaries(30)
    data = job.notification_data(block=0)
    assert len(data['hosts']) == 30 and 'hosts_left_out' not in data


@pytest.mark.django_db
def test_the_message_of_the_default_body_shows_the_mark_and_stays_small(job, summaries, settings, organization):
    settings.NOTIFICATION_MAX_HOSTS = 20
    summaries(2000, failed={1500})
    nt = NotificationTemplate.objects.create(
        name='hook',
        organization=organization,
        notification_type='webhook',
        notification_configuration=dict(url='http://example.org', http_method='POST', username='', password='', headers={}),
    )
    _, body = job.build_notification_message(nt, 'succeeded')
    metadata = json.loads(body)
    assert metadata['hosts_left_out'] == 1980 and len(metadata['hosts']) == 20 and 'host01500' in metadata['hosts']
    assert len(body) < 20000
