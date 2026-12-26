"""The final update of a job survives NUL characters and is retried only for temporary database errors."""

from unittest import mock

import pytest
from django.db import DataError, InterfaceError, OperationalError

from awx.main.models import Job, JobTemplate
from awx.main.utils.update_model import update_model


@pytest.fixture
def jt(inventory, project):
    return JobTemplate.objects.create(name='jt', inventory=inventory, project=project, playbook='helloworld.yml')


@pytest.mark.django_db
def test_nul_character_does_not_make_the_final_update_fail(jt):
    job = jt.create_unified_job()
    with mock.patch('awx.main.utils.update_model.time.sleep') as sleep:
        result = update_model(Job, job.pk, status='failed', job_explanation='bad \x00 byte', result_traceback='trace\x00back', _max_attempts=3)
    assert sleep.call_count == 0
    job.refresh_from_db()
    assert job.status == 'failed'
    assert job.job_explanation == 'bad  byte'
    assert result.result_traceback == 'traceback'


@pytest.mark.django_db
def test_nul_character_in_json_does_not_make_the_final_update_fail(jt):
    job = jt.create_unified_job()
    with mock.patch('awx.main.utils.update_model.time.sleep') as sleep:
        update_model(Job, job.pk, artifacts={'out': 'a\u0000b', 'list': ['x\u0000']}, _max_attempts=3)
    assert sleep.call_count == 0
    job.refresh_from_db()
    assert job.artifacts == {'out': 'ab', 'list': ['x']}


@pytest.mark.django_db
@pytest.mark.parametrize('error', [OperationalError, InterfaceError])
def test_temporary_database_errors_are_retried(jt, error):
    job = jt.create_unified_job()
    with mock.patch.object(Job.objects, 'get', side_effect=error), mock.patch('awx.main.utils.update_model.time.sleep') as sleep:
        with pytest.raises(error):
            update_model(Job, job.pk, _max_attempts=2)
    assert sleep.call_count == 2 * 5


@pytest.mark.django_db
def test_other_database_errors_are_not_retried(jt):
    job = jt.create_unified_job()
    with mock.patch.object(Job.objects, 'get', side_effect=DataError), mock.patch('awx.main.utils.update_model.time.sleep') as sleep:
        with pytest.raises(DataError):
            update_model(Job, job.pk, _max_attempts=5)
    assert sleep.call_count == 0
