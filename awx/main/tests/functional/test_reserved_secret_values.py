"""A secret that starts with $encrypted$ is refused where secrets are saved, a saved value like that gives a clear message."""

import json

import pytest

from awx.api.versioning import reverse
from awx.main.models import Credential, CredentialType, JobTemplate, Organization

BAD_VALUES = ['$encrypted$abc', '$encrypted$UTF8$AESCBC$xx']


@pytest.fixture(autouse=True)
def _no_managed_credential_types(db):
    # a database made with migrations already has the managed credential types that the fixtures create
    CredentialType.objects.all().delete()


def create_machine(post, admin, credentialtype_ssh, **inputs):
    body = {'name': 'machine', 'user': admin.pk, 'credential_type': credentialtype_ssh.pk, 'inputs': {'username': 'u', **inputs}}
    return post(reverse('api:credential_list'), body, admin, expect=None)


@pytest.mark.django_db
@pytest.mark.parametrize('value', BAD_VALUES)
def test_a_new_credential_secret_that_starts_with_encrypted_is_refused(post, admin, credentialtype_ssh, value):
    response = create_machine(post, admin, credentialtype_ssh, password=value)
    assert response.status_code == 400
    assert 'password' in json.dumps(response.data) and '$encrypted$' in json.dumps(response.data)


@pytest.mark.django_db
@pytest.mark.parametrize('value', BAD_VALUES)
def test_changing_a_credential_secret_to_a_value_that_starts_with_encrypted_is_refused(post, patch, admin, credentialtype_ssh, value):
    assert create_machine(post, admin, credentialtype_ssh, password='good').status_code == 201
    cred = Credential.objects.get(name='machine')
    response = patch(reverse('api:credential_detail', kwargs={'pk': cred.pk}), {'inputs': {'username': 'u', 'password': value}}, admin, expect=400)
    assert 'password' in json.dumps(response.data)


@pytest.mark.django_db
def test_sending_the_placeholder_alone_keeps_the_saved_secret(post, patch, admin, credentialtype_ssh):
    assert create_machine(post, admin, credentialtype_ssh, password='good').status_code == 201
    cred = Credential.objects.get(name='machine')
    patch(reverse('api:credential_detail', kwargs={'pk': cred.pk}), {'inputs': {'username': 'v', 'password': '$encrypted$'}}, admin, expect=200)
    cred.refresh_from_db()
    assert cred.get_input('password') == 'good' and cred.get_input('username') == 'v'


@pytest.fixture
def saved_bad_value(post, admin, credentialtype_ssh):
    """A credential as an older version could save it: the secret is plain text that starts with $encrypted$."""
    assert create_machine(post, admin, credentialtype_ssh, password='good').status_code == 201
    cred = Credential.objects.get(name='machine')
    cred.inputs['password'] = '$encrypted$abc'
    Credential.objects.filter(pk=cred.pk).update(inputs=cred.inputs)
    return Credential.objects.get(pk=cred.pk)


@pytest.mark.django_db
def test_a_saved_bad_value_can_be_left_alone_while_the_credential_is_edited(patch, admin, saved_bad_value):
    patch(reverse('api:credential_detail', kwargs={'pk': saved_bad_value.pk}), {'description': 'still editable'}, admin, expect=200)
    assert Credential.objects.get(pk=saved_bad_value.pk).inputs['password'] == '$encrypted$abc'


@pytest.mark.django_db
def test_a_saved_bad_value_gives_a_clear_message_when_it_is_used(saved_bad_value):
    from awx.main.utils.encryption import UnreadableSecret

    with pytest.raises(UnreadableSecret) as e:
        saved_bad_value.get_input('password')
    assert "'password'" in str(e.value) and 'Enter the value again' in str(e.value)


@pytest.mark.django_db
def test_copying_a_credential_with_a_saved_bad_value_is_a_400_with_a_message(post, admin, saved_bad_value):
    response = post(reverse('api:credential_copy', kwargs={'pk': saved_bad_value.pk}), {'name': 'copy'}, admin, expect=400)
    assert 'Enter the value again' in json.dumps(response.data)


@pytest.mark.django_db
@pytest.mark.parametrize('value', BAD_VALUES)
def test_notification_template_secret_is_refused(post, admin, value):
    org = Organization.objects.create(name='org')
    config = {'url': 'http://example.org/hook', 'http_method': 'POST', 'headers': {}, 'username': 'u', 'password': value, 'disable_ssl_verification': False}
    body = {'name': 'hook', 'organization': org.pk, 'notification_type': 'webhook', 'notification_configuration': config}
    response = post(reverse('api:notification_template_list'), body, admin, expect=400)
    assert 'password' in json.dumps(response.data)


@pytest.fixture
def survey_job_template(project, inventory, survey_spec_factory):
    return JobTemplate.objects.create(
        name='jt',
        project=project,
        playbook='helloworld.yml',
        inventory=inventory,
        survey_enabled=True,
        ask_variables_on_launch=False,
        survey_spec=survey_spec_factory([{'variable': 'pw', 'question_name': 'Q', 'type': 'password', 'required': False}]),
    )


@pytest.mark.django_db
@pytest.mark.parametrize('value', BAD_VALUES)
def test_survey_answer_in_a_schedule_is_refused(post, admin, survey_job_template, value):
    url = reverse('api:job_template_schedules_list', kwargs={'pk': survey_job_template.pk})
    body = {'name': 's', 'rrule': 'DTSTART:20151117T050000Z RRULE:FREQ=DAILY;INTERVAL=1;COUNT=1', 'extra_data': {'pw': value}}
    response = post(url, body, admin, expect=400)
    assert 'pw' in json.dumps(response.data)


@pytest.mark.django_db
@pytest.mark.parametrize('value', BAD_VALUES)
def test_survey_answer_at_launch_is_refused(post, admin, survey_job_template, value):
    response = post(reverse('api:job_template_launch', kwargs={'pk': survey_job_template.pk}), {'extra_vars': {'pw': value}}, admin, expect=400)
    assert 'pw' in json.dumps(response.data)


@pytest.mark.django_db
def test_survey_answer_with_the_placeholder_alone_still_means_no_answer(post, admin, survey_job_template):
    post(reverse('api:job_template_launch', kwargs={'pk': survey_job_template.pk}), {'extra_vars': {'pw': '$encrypted$'}}, admin, expect=201)


@pytest.mark.django_db
def test_survey_default_that_starts_with_encrypted_is_refused(post, admin, survey_job_template):
    spec = {
        'name': 's',
        'description': 'd',
        'spec': [{'variable': 'pw', 'question_name': 'Q', 'type': 'password', 'required': False, 'default': '$encrypted$abc'}],
    }
    response = post(reverse('api:job_template_survey_spec', kwargs={'pk': survey_job_template.pk}), spec, admin, expect=400)
    assert 'default' in json.dumps(response.data)


@pytest.mark.django_db
def test_survey_default_that_starts_with_encrypted_is_refused_when_there_is_a_saved_default(post, admin, survey_job_template):
    url = reverse('api:job_template_survey_spec', kwargs={'pk': survey_job_template.pk})
    question = {'variable': 'pw', 'question_name': 'Q', 'type': 'password', 'required': False}
    post(url, {'name': 's', 'description': 'd', 'spec': [{**question, 'default': 'first'}]}, admin, expect=200)
    post(url, {'name': 's', 'description': 'd', 'spec': [{**question, 'default': '$encrypted$'}]}, admin, expect=200)  # keeps the saved default
    response = post(url, {'name': 's', 'description': 'd', 'spec': [{**question, 'default': '$encrypted$abc'}]}, admin, expect=400)
    assert 'default' in json.dumps(response.data) and 'reserved' in json.dumps(response.data)


@pytest.mark.django_db
def test_encrypted_setting_that_starts_with_encrypted_is_refused(put, patch, admin):
    url = reverse('api:setting_singleton_detail', kwargs={'category_slug': 'logging'})
    patch(url, {'LOG_AGGREGATOR_PASSWORD': '$encrypted$'}, admin, expect=200)  # the placeholder alone changes nothing
    response = patch(url, {'LOG_AGGREGATOR_PASSWORD': '$encrypted$abc'}, admin, expect=400)
    assert 'LOG_AGGREGATOR_PASSWORD' in json.dumps(response.data)
