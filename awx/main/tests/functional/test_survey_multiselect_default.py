"""The default of a multiselect survey question is used when a job is launched without an answer."""

import json

import pytest

from awx.api.versioning import reverse
from awx.main.models import Job, JobTemplate, Schedule, WorkflowJobTemplate


def survey(**kwargs):
    element = dict(
        question_name='q', question_description='', required=False, variable='color', type='multiselect', choices='red\ngreen\nblue', default='red\nblue'
    )
    element.update(kwargs)
    return {'name': 'n', 'description': 'd', 'spec': [element]}


@pytest.fixture
def jt(inventory, project):
    return JobTemplate.objects.create(
        name='survey-jt',
        inventory=inventory,
        project=project,
        playbook='helloworld.yml',
        survey_enabled=True,
        survey_spec=survey(),
        ask_variables_on_launch=False,
    )


def extra_vars(job):
    return json.loads(job.extra_vars)


@pytest.mark.django_db
def test_multiselect_default_is_used_by_a_plain_launch(jt):
    assert extra_vars(jt.create_unified_job()) == {'color': ['red', 'blue']}


@pytest.mark.django_db
def test_multiselect_default_is_used_by_a_schedule(jt):
    schedule = Schedule.objects.create(name='s', rrule='DTSTART:20300101T000000Z RRULE:FREQ=DAILY;INTERVAL=1', unified_job_template=jt)
    job = jt.create_unified_job(**schedule.get_job_kwargs())
    assert extra_vars(job) == {'color': ['red', 'blue']}


@pytest.mark.django_db
def test_multiselect_default_is_used_by_a_workflow_step(jt):
    wfjt = WorkflowJobTemplate.objects.create(name='wf')
    wfjt.workflow_nodes.create(unified_job_template=jt)
    node = wfjt.create_unified_job().workflow_nodes.get()  # the node of the running workflow
    job = jt.create_unified_job(**node.get_job_kwargs())
    assert extra_vars(job) == {'color': ['red', 'blue']}


@pytest.mark.django_db
def test_multiselect_default_is_used_by_the_api_launch(jt, post, admin_user):
    response = post(reverse('api:job_template_launch', kwargs={'pk': jt.pk}), {}, admin_user, expect=201)
    assert extra_vars(Job.objects.get(pk=response.data['job'])) == {'color': ['red', 'blue']}


@pytest.mark.django_db
def test_answer_wins_over_multiselect_default(jt):
    job = jt.create_unified_job(extra_vars={'color': ['green']})
    assert extra_vars(job) == {'color': ['green']}


@pytest.mark.django_db
@pytest.mark.parametrize('default', ['', None, 'purple', 'red\npurple'])
def test_unusable_multiselect_default_is_still_ignored(jt, default):
    jt.survey_spec = survey(default=default)
    jt.save()
    assert 'color' not in extra_vars(jt.create_unified_job())


@pytest.mark.django_db
def test_multiselect_default_as_list_still_works(jt):
    jt.survey_spec = survey(default=['green'])
    jt.save()
    assert extra_vars(jt.create_unified_job()) == {'color': ['green']}
