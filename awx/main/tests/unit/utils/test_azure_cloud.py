"""The field "Cloud Environment" of the Azure Key Vault credential decides where the lookup logs in, in the thread of that lookup only."""

import threading

import pytest
from azure.identity import ManagedIdentityCredential
from awx_plugins.credentials import azure_kv

from awx.main.models.credential import ManagedCredentialType
from awx.main.utils.external_credentials import azure_authority, guarded_lookup, normalize_azure_kv_plugin

KWARGS = {'url': 'https://vault.example.net', 'tenant': 'tenant-id', 'client': 'client-id', 'secret': 'client-secret'}
PUBLIC = 'https://login.microsoftonline.com'
CLOUDS = {
    'AzureChinaCloud': 'https://login.chinacloudapi.cn',
    'AzureUSGovernment': 'https://login.microsoftonline.us',
    'AzureGermanCloud': 'https://login.microsoftonline.de',
}


def credential_made_in(cloud_name, **kwargs):
    """The credential that the plugin builds for a lookup with this cloud."""
    with guarded_lookup('azure_kv', {**KWARGS, **kwargs, 'cloud_name': cloud_name}):
        return azure_kv._initialize_credential(KWARGS['tenant'], KWARGS['client'], KWARGS['secret'])


@pytest.fixture(autouse=True)
def _no_authority_in_environment(monkeypatch):
    monkeypatch.delenv('AZURE_AUTHORITY_HOST', raising=False)


@pytest.mark.parametrize('cloud_name, authority', [('AzureCloud', PUBLIC), *CLOUDS.items()])
def test_each_cloud_logs_in_at_its_own_address(cloud_name, authority):
    assert credential_made_in(cloud_name)._authority == authority


def test_without_a_cloud_or_with_an_unknown_one_the_public_cloud_is_used():
    assert credential_made_in('')._authority == PUBLIC
    assert credential_made_in(None)._authority == PUBLIC
    assert credential_made_in('NoSuchCloud')._authority == PUBLIC
    assert azure_authority('NoSuchCloud') is None


def test_an_address_set_by_the_administrator_wins(monkeypatch):
    monkeypatch.setenv('AZURE_AUTHORITY_HOST', 'https://login.example.test')
    assert credential_made_in('AzureChinaCloud')._authority == 'https://login.example.test'


def test_the_environment_is_not_changed_and_the_cloud_does_not_stay_after_the_lookup(monkeypatch):
    import os

    credential_made_in('AzureChinaCloud')
    assert 'AZURE_AUTHORITY_HOST' not in os.environ
    assert azure_kv._initialize_credential(KWARGS['tenant'], KWARGS['client'], KWARGS['secret'])._authority == PUBLIC


def test_a_lookup_in_another_thread_does_not_get_the_cloud_of_this_one():
    inside, may_finish, seen = threading.Event(), threading.Event(), {}

    def lookup_in_china():
        with guarded_lookup('azure_kv', {**KWARGS, 'cloud_name': 'AzureChinaCloud'}):
            seen['china'] = azure_kv._initialize_credential('t', 'c', 's')._authority
            inside.set()
            may_finish.wait(10)

    thread = threading.Thread(target=lookup_in_china)
    thread.start()
    assert inside.wait(10)
    try:
        other = {}
        # a lookup of the public cloud and code that is no lookup at all, while the lookup in China is running
        worker = threading.Thread(target=lambda: other.update(plain=azure_kv._initialize_credential('t', 'c', 's')._authority))
        worker.start()
        worker.join(10)
        with guarded_lookup('azure_kv', {**KWARGS, 'cloud_name': 'AzureCloud'}):
            other['public'] = azure_kv._initialize_credential('t', 'c', 's')._authority
    finally:
        may_finish.set()
        thread.join(10)
    assert seen['china'] == CLOUDS['AzureChinaCloud']
    assert other == {'plain': PUBLIC, 'public': PUBLIC}


def test_the_managed_identity_has_no_cloud_to_choose(settings):
    settings.CREDENTIAL_LOOKUP_AMBIENT_AUTH_ALLOW_LIST = [KWARGS['url']]
    with guarded_lookup('azure_kv', {**KWARGS, 'cloud_name': 'AzureChinaCloud', 'secret': ''}):
        assert isinstance(azure_kv._initialize_credential('t', 'c', ''), ManagedIdentityCredential)


def test_the_choices_have_a_fixed_order_with_the_public_cloud_first():
    registry_choices = [f for f in ManagedCredentialType.registry['azure_kv'].inputs['fields'] if f['id'] == 'cloud_name'][0]['choices']
    assert registry_choices[0] == 'AzureCloud'
    assert registry_choices[1:] == sorted(registry_choices[1:])
    assert set(registry_choices) == {'AzureCloud', *CLOUDS}


@pytest.mark.parametrize('order', [['b', 'a', 'default', 'c'], ['c', 'default', 'b', 'a'], ['default', 'a', 'b', 'c']])
def test_normalizing_does_not_depend_on_the_given_order(order):
    plugin = type('Plugin', (), {'inputs': {'fields': [{'id': 'cloud_name', 'choices': list(order), 'default': 'default'}]}})
    normalize_azure_kv_plugin(plugin)
    assert plugin.inputs['fields'][0]['choices'] == ['default', 'a', 'b', 'c']
