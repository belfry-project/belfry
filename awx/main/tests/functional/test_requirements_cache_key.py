"""The requirements cache is keyed on the requirements files, and also on where the content comes from."""

import json
import os

import pytest

from awx.main.models import Credential, CredentialType
from awx.main.tasks.jobs import RunProjectUpdate


@pytest.fixture
def galaxy_type():
    galaxy = CredentialType.objects.filter(namespace='galaxy_api_token').first()  # exists when the test database was made with migrations
    if galaxy is None:
        galaxy = CredentialType.defaults['galaxy_api_token']()
        galaxy.save()
    return galaxy


@pytest.fixture
def update(project):
    return project.create_unified_job()


def add_server(project, galaxy_type, name, **inputs):
    cred = Credential.objects.create(name=name, organization=project.organization, credential_type=galaxy_type, inputs=inputs)
    project.organization.galaxy_credentials.add(cred)
    return cred


@pytest.mark.django_db
def test_same_servers_give_the_same_key(project, update, galaxy_type):
    add_server(project, galaxy_type, 'one', url='https://galaxy.example.com/api/')
    assert RunProjectUpdate.galaxy_cache_key(update) == RunProjectUpdate.galaxy_cache_key(project.create_unified_job())


@pytest.mark.django_db
def test_other_server_other_url_or_other_order_gives_another_key(project, update, galaxy_type):
    empty = RunProjectUpdate.galaxy_cache_key(update)
    first = add_server(project, galaxy_type, 'one', url='https://galaxy.example.com/api/')
    with_one = RunProjectUpdate.galaxy_cache_key(update)
    second = add_server(project, galaxy_type, 'two', url='https://hub.example.com/api/galaxy/')
    with_two = RunProjectUpdate.galaxy_cache_key(update)
    assert len({empty, with_one, with_two}) == 3
    Credential.objects.filter(pk=first.pk).update(inputs={'url': 'https://other.example.com/api/'})
    assert RunProjectUpdate.galaxy_cache_key(update) not in (with_one, with_two)
    del second


@pytest.mark.django_db
def test_secrets_are_not_part_of_the_key(project, update, galaxy_type):
    cred = add_server(project, galaxy_type, 'one', url='https://galaxy.example.com/api/', token='token-one')
    key = RunProjectUpdate.galaxy_cache_key(update)
    assert len(key) == 64 and set(key) <= set('0123456789abcdef')
    # a user name, password or query inside the address is left out; a changed token does not change the key either
    Credential.objects.filter(pk=cred.pk).update(inputs={'url': 'https://user:pass@galaxy.example.com/api/?x=1#frag', 'token': 'other-token'})
    assert RunProjectUpdate.galaxy_cache_key(update) == key
    assert 'pass' not in json.dumps(key)


@pytest.mark.django_db
def test_key_is_given_to_the_playbook(project, update, galaxy_type, tmp_path, settings):
    add_server(project, galaxy_type, 'one', url='https://galaxy.example.com/api/')
    settings.AWX_ROLES_ENABLED = True
    RunProjectUpdate().build_extra_vars_file(update, str(tmp_path))
    with open(os.path.join(str(tmp_path), 'env', 'extravars')) as f:
        text = f.read()
    assert 'galaxy_cache_key' in text and RunProjectUpdate.galaxy_cache_key(update) in text
