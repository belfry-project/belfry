"""Copying, creating or renaming an object to a name that is in use answers with a message about the name, not the database text."""

import pytest

from awx.api.versioning import reverse
from awx.main.models import Credential, ExecutionEnvironment, Inventory, JobTemplate, NotificationTemplate, Project, WorkflowJobTemplate


@pytest.fixture
def pairs(organization, credentialtype_ssh, inventory, project):
    """Two objects of every type with a unique name, `a` and `b`, in the same organization."""
    out = {}
    for n in 'ab':
        out.setdefault('credential', []).append(Credential.objects.create(name=n, organization=organization, credential_type=credentialtype_ssh))
        out.setdefault('inventory', []).append(Inventory.objects.create(name=n, organization=organization))
        out.setdefault('project', []).append(Project.objects.create(name=n, organization=organization, scm_type=''))
        out.setdefault('job_template', []).append(
            JobTemplate.objects.create(name=n, organization=organization, inventory=inventory, project=project, playbook='helloworld.yml')
        )
        out.setdefault('workflow_job_template', []).append(WorkflowJobTemplate.objects.create(name=n, organization=organization))
        out.setdefault('notification_template', []).append(
            NotificationTemplate.objects.create(
                name=n,
                organization=organization,
                notification_type='webhook',
                notification_configuration={
                    'url': 'http://localhost',
                    'headers': {},
                    'username': '',
                    'password': '',
                    'disable_ssl_verification': False,
                    'http_method': 'POST',
                },
            )
        )
        out.setdefault('execution_environment', []).append(ExecutionEnvironment.objects.create(name=n, image='quay.io/x/' + n))
    return out


TYPES = ['credential', 'inventory', 'project', 'job_template', 'workflow_job_template', 'notification_template', 'execution_environment']


def no_database_text(response):
    text = str(response.data)
    assert not any(word in text for word in ('duplicate key', 'violates', 'constraint', 'UNIQUE', 'DETAIL', 'main_'))
    assert 'already exists' in text or 'already in use' in text


def assert_clear(response, kind):
    """A copy bypasses the serializer checks, so the database answers: that must name the field `name`."""
    no_database_text(response)
    assert 'name' in response.data
    message = str(response.data['name'][0])
    assert message.startswith('This name is already in use by another ') and not message.startswith('A ')


@pytest.mark.django_db
@pytest.mark.parametrize('kind', TYPES)
def test_copy_to_existing_name(post, admin, pairs, kind):
    a, b = pairs[kind]
    response = post(reverse(f'api:{kind}_copy', kwargs={'pk': a.pk}), {'name': b.name}, admin, expect=400)
    assert_clear(response, kind)


@pytest.mark.django_db
@pytest.mark.parametrize('kind', TYPES)
def test_rename_to_existing_name(patch, admin, pairs, kind):
    a, b = pairs[kind]
    response = patch(reverse(f'api:{kind}_detail', kwargs={'pk': a.pk}), {'name': b.name}, admin, expect=400)
    no_database_text(response)


@pytest.mark.django_db
@pytest.mark.parametrize('kind', TYPES)
def test_create_with_existing_name(post, admin, pairs, organization, kind, credentialtype_ssh, inventory, project):
    a, b = pairs[kind]
    data = {'name': b.name, 'organization': organization.pk}
    data.update(
        {
            'credential': {'credential_type': credentialtype_ssh.pk, 'inputs': {}},
            'inventory': {},
            'project': {'scm_type': ''},
            'job_template': {'inventory': inventory.pk, 'project': project.pk, 'playbook': 'helloworld.yml'},
            'workflow_job_template': {},
            'notification_template': {'notification_type': 'webhook', 'notification_configuration': {'url': 'http://localhost', 'headers': {}}},
            'execution_environment': {'image': 'quay.io/x/new'},
        }[kind]
    )
    response = post(reverse(f'api:{kind}_list'), data, admin, expect=400)
    no_database_text(response)


@pytest.mark.django_db
def test_postgresql_unique_violation_names_the_field():
    """PostgreSQL gives the columns in the detail of the error; the tests run on SQLite, so build that error by hand."""
    import psycopg
    from django.db import IntegrityError
    from awx.api.views import integrity_error_detail

    class Violation(psycopg.errors.UniqueViolation):
        @property
        def diag(self):
            class D:
                table_name = 'main_inventory'
                message_detail = 'Key (name, organization_id)=(a, 1) already exists.'

            return D()

    exc = IntegrityError('duplicate key value violates unique constraint "x"')
    exc.__cause__ = Violation()
    assert integrity_error_detail(exc) == {'name': ['This name is already in use by another inventory with the same organization.']}
    exc.__cause__ = psycopg.errors.NotNullViolation()
    assert 'violates' not in str(integrity_error_detail(exc))
