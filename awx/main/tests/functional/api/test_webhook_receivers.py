"""Webhook receivers: bad headers, ping, and the same delivery twice."""

import hmac
import json
from hashlib import sha1

import pytest
from django.db import connection, transaction

from awx.api.versioning import reverse
from awx.main.models import Job, JobTemplate

SECRET = 'synthetic-secret'
BODY = json.dumps({'after': 'abc123', 'ref': 'refs/heads/main', 'project': {'id': 5, 'web_url': 'https://git.example.invalid/g/p'}})


def sign(body, key=SECRET):
    return 'sha1=' + hmac.new(key.encode(), body.encode(), sha1).hexdigest()


@pytest.fixture
def jt(inventory, project):
    template = JobTemplate.objects.create(name='hook-jt', inventory=inventory, project=project, playbook='helloworld.yml', webhook_service='github')
    JobTemplate.objects.filter(pk=template.pk).update(webhook_key=SECRET)  # saving generates a key of its own
    return template


def url(jt, service):
    return reverse(f'api:webhook_receiver_{service}', kwargs={'model_kwarg': 'job_templates', 'pk': jt.pk})


def github_headers(body=BODY, event='push', delivery='delivery-1', signature=None):
    headers = {'HTTP_X_GITHUB_EVENT': event, 'HTTP_X_GITHUB_DELIVERY': delivery, 'HTTP_X_HUB_SIGNATURE': signature if signature is not None else sign(body)}
    return {k: v for k, v in headers.items() if v is not None}


def deliver(post, jt, service='github', body=BODY, expect=None, **headers):
    response = post(url(jt, service), data=body, content_type='application/json', expect=expect, **headers)
    if response.status_code >= 400:
        transaction.set_rollback(False)  # the error handler marks the transaction of the test as failed, as it does for a request
    return response


@pytest.mark.django_db
def test_delivery_starts_one_job(jt, post):
    deliver(post, jt, expect=202, **github_headers())
    assert Job.objects.filter(unified_job_template=jt, launch_type='webhook').count() == 1


@pytest.mark.django_db
def test_same_delivery_again_starts_no_second_job(jt, post):
    deliver(post, jt, expect=202, **github_headers())
    response = deliver(post, jt, expect=202, **github_headers())
    assert 'previously received' in str(response.data['message'])
    assert Job.objects.filter(unified_job_template=jt).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize('signature', ['nodash', 'sha1', 'sha1=', '=abc', 'sha1=a=b', 'md5=abc', 'sha256=abc', ''])
def test_bad_signature_header_is_refused_not_a_server_error(jt, post, signature):
    deliver(post, jt, expect=403, **github_headers(signature=signature))
    assert Job.objects.count() == 0


@pytest.mark.django_db
def test_missing_signature_header_is_refused(jt, post):
    headers = github_headers()
    del headers['HTTP_X_HUB_SIGNATURE']
    deliver(post, jt, expect=403, **headers)


@pytest.mark.django_db
def test_wrong_signature_is_refused(jt, post):
    deliver(post, jt, expect=403, **github_headers(signature=sign(BODY, key='other')))


@pytest.mark.django_db
def test_missing_delivery_header_is_a_bad_request(jt, post):
    headers = github_headers()
    del headers['HTTP_X_GITHUB_DELIVERY']
    deliver(post, jt, expect=400, **headers)
    assert Job.objects.count() == 0


@pytest.mark.django_db
@pytest.mark.parametrize('body', ['[]', '"text"', '5', 'null'])
def test_payload_that_is_not_an_object_is_not_a_server_error(jt, post, body):
    response = deliver(post, jt, body=body, **github_headers(body=body, event='pull_request'))
    assert response.status_code in (202, 400)


@pytest.mark.django_db
def test_github_ping_is_answered_without_a_job(jt, post):
    response = deliver(post, jt, expect=200, **github_headers(event='ping'))
    assert 'ignored' in str(response.data['message'])
    assert Job.objects.count() == 0


@pytest.mark.django_db
def test_github_ping_still_needs_a_valid_signature(jt, post):
    deliver(post, jt, expect=403, **github_headers(event='ping', signature=sign(BODY, key='other')))


@pytest.mark.django_db
@pytest.mark.parametrize('signature', ['nodash', 'sha1', '', 'sha1='])
def test_bitbucket_bad_signature_header(jt, post, signature):
    JobTemplate.objects.filter(pk=jt.pk).update(webhook_service='bitbucket_dc')
    deliver(post, jt, service='bitbucket_dc', expect=403, HTTP_X_EVENT_KEY='repo:refs_changed', HTTP_X_REQUEST_ID='r1', HTTP_X_HUB_SIGNATURE=signature)


@pytest.mark.django_db
def test_bitbucket_missing_request_id_is_a_bad_request(jt, post):
    JobTemplate.objects.filter(pk=jt.pk).update(webhook_service='bitbucket_dc')
    deliver(post, jt, service='bitbucket_dc', expect=400, HTTP_X_EVENT_KEY='repo:refs_changed', HTTP_X_HUB_SIGNATURE=sign(BODY))


@pytest.mark.django_db
@pytest.mark.parametrize('event', ['Push Hook', 'Tag Push Hook', 'Merge Request Hook', 'Issue Hook', 'Note Hook', 'Pipeline Hook', 'Release Hook'])
def test_every_gitlab_event_still_starts_a_job(jt, post, event):
    # GitLab has no ping and the events are chosen per webhook in GitLab, so every event keeps starting a job as before
    JobTemplate.objects.filter(pk=jt.pk).update(webhook_service='gitlab')
    deliver(post, jt, service='gitlab', expect=202, HTTP_X_GITLAB_EVENT=event, HTTP_X_GITLAB_TOKEN=SECRET)
    assert Job.objects.filter(unified_job_template=jt, launch_type='webhook').count() == 1


@pytest.mark.django_db
def test_gitlab_wrong_token_is_refused(jt, post):
    JobTemplate.objects.filter(pk=jt.pk).update(webhook_service='gitlab')
    deliver(post, jt, service='gitlab', expect=403, HTTP_X_GITLAB_EVENT='Push Hook', HTTP_X_GITLAB_TOKEN='wrong')


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='the lock is a PostgreSQL advisory lock')
def test_delivery_lock_is_held_until_the_end_of_the_transaction_and_is_per_delivery():
    import psycopg

    from awx.api.views.webhooks import lock_delivery

    settings_dict = connection.settings_dict
    key = "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))"
    with psycopg.connect(host=settings_dict['HOST'], port=settings_dict['PORT'], user=settings_dict['USER'], dbname=connection.settings_dict['NAME']) as other:
        lock_delivery(7, 'delivery-x')
        # another connection cannot take the lock of the same delivery while this transaction goes on, but can take another one
        assert other.execute(key, ['webhook_delivery_7_delivery-x']).fetchone() == (False,)
        assert other.execute(key, ['webhook_delivery_7_delivery-y']).fetchone() == (True,)
        assert other.execute(key, ['webhook_delivery_8_delivery-x']).fetchone() == (True,)
