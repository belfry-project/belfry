"""NUL characters and lone surrogates cannot be stored: the API says so with the name of the field, it is not an error 500."""

import json

import pytest

from awx.api.versioning import reverse
from awx.main.models import Credential, CredentialType


@pytest.fixture(autouse=True)
def _no_managed_credential_types(db):
    # a database made with migrations already has the managed credential types that the fixtures create
    CredentialType.objects.all().delete()


@pytest.fixture(autouse=True)
def _no_migration_check(monkeypatch):
    # the test database is created without migrations, so there is no django_migrations table for the middleware to read
    monkeypatch.setattr('awx.main.middleware.is_migrating', lambda: False)


def send(client, user, url, body):
    """The body is sent as text, because JSON with \\u0000 or a lone \\ud800 cannot be made by the test client from a Python str."""
    client.force_login(user)
    return client.post(url, body, content_type='application/json')


@pytest.mark.django_db
@pytest.mark.parametrize('escape', ['\\u0000', '\\ud800', '\\udfff'])
@pytest.mark.parametrize('where', ['secret', 'normal'])
def test_a_bad_character_in_a_credential_is_a_400_with_the_field_name(client, admin, credentialtype_ssh, escape, where):
    password = 'a%sb' % escape if where == 'secret' else 'fine'
    description = 'a%sb' % escape if where == 'normal' else 'fine'
    body = '{"name": "m", "description": "%s", "user": %d, "credential_type": %d, "inputs": {"username": "u", "password": "%s"}}' % (
        description,
        admin.pk,
        credentialtype_ssh.pk,
        password,
    )
    response = send(client, admin, reverse('api:credential_list'), body)
    assert response.status_code == 400, response.content[:300]
    detail = json.dumps(response.json())
    assert ('inputs.password' if where == 'secret' else 'description') in detail
    assert not Credential.objects.filter(name='m').exists()


@pytest.mark.django_db
def test_the_field_name_is_found_in_a_list_and_in_a_key(client, admin):
    response = send(client, admin, reverse('api:credential_list'), '{"a": [{"b": ["x\\u0000"]}]}')
    assert response.status_code == 400 and 'a[0].b[0]' in json.dumps(response.json())
    response = send(client, admin, reverse('api:credential_list'), '{"k\\ud800": 1}')
    assert response.status_code == 400 and 'name of a field' in json.dumps(response.json())


@pytest.mark.django_db
def test_other_characters_are_accepted(post, admin, credentialtype_ssh):
    body = {'name': 'ok', 'description': 'tab\t newline\n emoji \U0001f600 ü', 'user': admin.pk, 'credential_type': credentialtype_ssh.pk}
    body['inputs'] = {'username': 'u', 'password': 'p\U0001f600 x'}
    post(reverse('api:credential_list'), body, admin, expect=201)


@pytest.mark.django_db
def test_an_action_without_a_body_still_works_with_another_content_type(client, admin, project):
    # `curl -X POST -d ''` sends a form content type, which the API does not parse; an action that needs no body must not care
    update = project.create_unified_job(_eager_fields={'status': 'pending'})
    client.force_login(admin)
    response = client.post(reverse('api:project_update_cancel', kwargs={'pk': update.pk}), data='', content_type='application/x-www-form-urlencoded')
    assert response.status_code == 202, response.content
