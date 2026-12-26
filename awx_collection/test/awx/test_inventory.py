from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from awx.main.models import Inventory


@pytest.mark.django_db
def test_inventory_create(run_module, admin_user, organization):
    # Create an insights credential

    result = run_module(
        'inventory',
        {
            'name': 'foo-inventory',
            'organization': organization.name,
            'variables': {'foo': 'bar', 'another-foo': {'barz': 'bar2'}},
            'state': 'present',
        },
        admin_user,
    )
    assert not result.get('failed', False), result.get('msg', result)

    inv = Inventory.objects.get(name='foo-inventory')
    assert inv.variables == '{"foo": "bar", "another-foo": {"barz": "bar2"}}'

    result.pop('module_args', None)
    result.pop('invocation', None)
    assert result == {"name": "foo-inventory", "id": inv.id, "changed": True}

    assert inv.organization_id == organization.id


@pytest.mark.django_db
def test_invalid_smart_inventory_create(run_module, admin_user, organization):
    result = run_module(
        'inventory',
        {'name': 'foo-inventory', 'organization': organization.name, 'kind': 'smart', 'host_filter': 'ansible', 'state': 'present'},
        admin_user,
    )
    assert result.get('failed', False), result

    assert 'Invalid query ansible' in result['msg']


@pytest.mark.django_db
def test_valid_smart_inventory_create(run_module, admin_user, organization):
    result = run_module(
        'inventory',
        {'name': 'foo-inventory', 'organization': organization.name, 'kind': 'smart', 'host_filter': 'name=my_host', 'state': 'present'},
        admin_user,
    )
    assert not result.get('failed', False), result

    inv = Inventory.objects.get(name='foo-inventory')
    assert inv.host_filter == 'name=my_host'
    assert inv.kind == 'smart'
    assert inv.organization_id == organization.id


@pytest.mark.django_db
@pytest.mark.parametrize('check_mode', [False, True])
@pytest.mark.parametrize('stored', ['{"a": "\\u00e9", "b": [1, 2]}', '---\na: é\nb:\n- 1\n- 2\n', '{\n  "b": [1, 2],\n  "a": "é"\n}'])
def test_inventory_variables_that_did_not_change_are_no_change(run_module, collection_import, mocker, admin_user, organization, stored, check_mode):
    # the same variables, written another way (JSON or YAML, other order or spacing), are no change and send no request
    controller_api = collection_import('plugins.module_utils.controller_api')
    inv = Inventory.objects.create(name='foo-inventory', organization=organization, variables=stored)
    patch = mocker.spy(controller_api.ControllerAPIModule, 'patch_endpoint')
    params = {'name': 'foo-inventory', 'organization': organization.name, 'variables': {'a': 'é', 'b': [1, 2]}}
    result = run_module('inventory', dict(params, _ansible_check_mode=check_mode), admin_user)
    assert not result.get('failed', False), result.get('msg', result)
    assert result['changed'] is False
    assert patch.call_count == 0
    inv.refresh_from_db()
    assert inv.variables == stored


@pytest.mark.django_db
@pytest.mark.parametrize('check_mode', [False, True])
def test_inventory_variables_that_changed_are_a_change(run_module, admin_user, organization, check_mode):
    inv = Inventory.objects.create(name='foo-inventory', organization=organization, variables='---\na: 1\n')
    params = {'name': 'foo-inventory', 'organization': organization.name, 'variables': {'a': 2}, '_ansible_check_mode': check_mode}
    result = run_module('inventory', params, admin_user)
    assert not result.get('failed', False), result.get('msg', result)
    assert result['changed'] is True
    inv.refresh_from_db()
    assert (inv.variables == '---\na: 1\n') if check_mode else (inv.variables == '{"a": 2}')


@pytest.mark.django_db
@pytest.mark.parametrize('check_mode', [False, True])
def test_inventory_second_run_is_no_change(run_module, collection_import, mocker, admin_user, organization, check_mode):
    params = {'name': 'foo-inventory', 'organization': organization.name, 'variables': {'foo': 'bar'}, 'description': 'd'}
    assert run_module('inventory', dict(params), admin_user)['changed'] is True
    controller_api = collection_import('plugins.module_utils.controller_api')
    patch = mocker.spy(controller_api.ControllerAPIModule, 'patch_endpoint')
    result = run_module('inventory', dict(params, _ansible_check_mode=check_mode), admin_user)
    assert not result.get('failed', False), result
    assert result['changed'] is False, result
    assert patch.call_count == 0
