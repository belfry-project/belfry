"""The install bundle of an instance works on a minimal image without steps by hand."""

from types import SimpleNamespace
from unittest import mock

import pytest
import yaml

from awx.api.views.instance_install_bundle import generate_group_vars_all_yml, generate_inventory_yml, generate_playbook


def instance(node_type='execution', hostname='exec1.example.com'):
    peers = mock.MagicMock()
    peers.select_related.return_value = []
    return SimpleNamespace(node_type=node_type, hostname=hostname, peers=peers, canonical_address=None)


def tasks(node_type='execution'):
    return yaml.safe_load(generate_playbook(instance(node_type)))[0]['tasks']


@pytest.mark.parametrize('node_type', ['execution', 'hop'])
def test_python3_packaging_is_installed_before_anything_that_needs_pip(node_type):
    found = tasks(node_type)
    names = [t.get('name') for t in found]
    assert names[0] == 'Install python3-packaging'
    assert found[0]['ansible.builtin.package'] == {'name': 'python3-packaging', 'state': 'present'}
    # the roles (which install Python packages) come after it
    assert all('import_role' in t for t in found[names.index('Create the receptor user') + 1 :])


@pytest.mark.parametrize('node_type', ['execution', 'hop'])
def test_the_user_gets_the_group_that_the_service_runs_with(node_type):
    found = {t['name']: t for t in tasks(node_type) if 'name' in t}
    user = found['Create the receptor user']['user']
    assert user['group'] == '{{ receptor_group }}'
    assert user['name'] == '{{ receptor_user }}'
    assert yaml.safe_load(generate_group_vars_all_yml(instance(node_type)))['receptor_group'] == 'awx'


@pytest.mark.parametrize('hostname', ['exec1.example.com', '192.0.2.10', 'localhost'])
def test_the_node_keeps_the_name_of_the_instance_when_ansible_host_is_another_address(hostname):
    group_vars = yaml.safe_load(generate_group_vars_all_yml(instance(hostname=hostname)))
    assert group_vars['routable_hostname'] == hostname
    inventory = yaml.safe_load(generate_inventory_yml(instance(hostname=hostname)))
    # ansible_host may be changed by the user; the name of the node is not taken from it any more
    assert inventory['all']['hosts']['remote-execution']['ansible_host'] == hostname
    assert 'routable_hostname' not in inventory['all']['hosts']['remote-execution']


def test_the_rest_of_the_bundle_is_as_before():
    group_vars = yaml.safe_load(generate_group_vars_all_yml(instance()))
    assert group_vars['receptor_user'] == 'awx'
    assert group_vars['podman_group'] == '{{ receptor_group }}'
    assert group_vars['receptor_listener'] is False
    assert 'additional_python_packages' in group_vars
