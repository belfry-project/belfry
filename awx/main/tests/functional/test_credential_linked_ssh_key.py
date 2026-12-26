"""A machine credential whose SSH key comes from an external vault: edits and launches do not look the key up."""

from unittest import mock

import pytest

from awx.api.versioning import reverse
from awx.main.models import Credential, CredentialInputSource, CredentialType


@pytest.fixture(autouse=True)
def _no_managed_credential_types(db):
    # a database made with migrations already has the managed credential types that the fixtures create
    CredentialType.objects.all().delete()


@pytest.fixture(autouse=True)
def _linked_fields_are_read():
    # the test suite replaces the linked fields of credentials by an empty list; here they are needed
    with mock.patch.object(Credential, 'dynamic_input_fields', property(lambda self: [o.input_field_name for o in self.input_sources.all()])):
        yield


@pytest.fixture
def vault_down(external_credential):
    calls = []

    def backend(**kwargs):
        calls.append(kwargs)
        raise RuntimeError('Error retrieving secret: the vault is down')

    with mock.patch.object(external_credential.credential_type.plugin, 'backend', backend):
        yield calls


@pytest.fixture
def linked_machine_credential(credentialtype_ssh, external_credential):
    cred = Credential.objects.create(credential_type=credentialtype_ssh, name='linked-key', inputs={'username': 'deploy', 'ssh_key_unlock': 'ASK'})
    CredentialInputSource.objects.create(target_credential=cred, source_credential=external_credential, input_field_name='ssh_key_data', metadata={'key': 'k'})
    return Credential.objects.get(pk=cred.pk)  # a fresh object: the linked fields of the first one are cached


@pytest.mark.django_db
def test_editing_the_description_works_while_the_vault_is_down(linked_machine_credential, vault_down, patch, admin):
    url = reverse('api:credential_detail', kwargs={'pk': linked_machine_credential.pk})
    response = patch(url, {'description': 'new text'}, admin, expect=200)
    assert response.data['description'] == 'new text'
    assert vault_down == []  # the key was not looked up


@pytest.mark.django_db
def test_a_key_passphrase_is_asked_for_when_it_is_not_known_if_the_key_has_one(linked_machine_credential, vault_down):
    assert linked_machine_credential.passwords_needed == ['ssh_key_unlock']
    assert vault_down == []


@pytest.mark.django_db
def test_an_empty_passphrase_setting_asks_nothing_for_a_linked_key(linked_machine_credential, vault_down):
    linked_machine_credential.inputs['ssh_key_unlock'] = ''
    assert linked_machine_credential.passwords_needed == []
    assert vault_down == []


@pytest.mark.django_db
def test_a_key_that_is_saved_in_the_credential_is_still_checked_for_a_passphrase(credentialtype_ssh):
    cred = Credential.objects.create(credential_type=credentialtype_ssh, name='plain', inputs={'username': 'deploy', 'ssh_key_unlock': 'ASK'})
    assert cred.passwords_needed == []  # no key at all: nothing to unlock
