import json

import pytest

from awx.main.management.commands import inventory_import
from awx.main.models import Host, InventorySource


def run(source, data, **options):
    inventory_update = source.create_unified_job()
    inventory_import.Command().perform_update(dict(options), json.loads(json.dumps(data)), inventory_update)


def hosts_data(names):
    """names: instance id -> host name"""
    return {'_meta': {'hostvars': {name: {'id': instance_id} for instance_id, name in names.items()}}, 'ungrouped': {'hosts': list(names.values())}}


def state(inventory):
    return sorted(inventory.hosts.values_list('name', 'instance_id'))


@pytest.fixture
def source(inventory):
    return InventorySource.objects.create(inventory=inventory, source='gce')


@pytest.mark.django_db
@pytest.mark.parametrize('overwrite', [True, False])
class TestRenamedHosts:
    def test_swap(self, inventory, source, overwrite):
        run(source, hosts_data({'i1': 'a', 'i2': 'b'}), overwrite=overwrite, instance_id_var='id')
        pks = dict(inventory.hosts.values_list('instance_id', 'pk'))
        run(source, hosts_data({'i1': 'b', 'i2': 'a'}), overwrite=overwrite, instance_id_var='id')
        assert state(inventory) == [('a', 'i2'), ('b', 'i1')]
        assert dict(inventory.hosts.values_list('instance_id', 'pk')) == pks
        # and again, with the names back
        run(source, hosts_data({'i1': 'a', 'i2': 'b'}), overwrite=overwrite, instance_id_var='id')
        assert state(inventory) == [('a', 'i1'), ('b', 'i2')]

    def test_chain_of_three(self, inventory, source, overwrite):
        run(source, hosts_data({'i1': 'a', 'i2': 'b', 'i3': 'c'}), overwrite=overwrite, instance_id_var='id')
        run(source, hosts_data({'i1': 'b', 'i2': 'c', 'i3': 'a'}), overwrite=overwrite, instance_id_var='id')
        assert state(inventory) == [('a', 'i3'), ('b', 'i1'), ('c', 'i2')]

    def test_name_moves_to_the_next_host_and_a_new_host_takes_the_old_name(self, inventory, source, overwrite):
        run(source, hosts_data({'i1': 'a', 'i2': 'b'}), overwrite=overwrite, instance_id_var='id')
        run(source, hosts_data({'i1': 'b', 'i2': 'c', 'i9': 'a'}), overwrite=overwrite, instance_id_var='id')
        assert state(inventory) == [('a', 'i9'), ('b', 'i1'), ('c', 'i2')]

    def test_host_made_by_hand_holds_the_new_name(self, inventory, source, overwrite):
        run(source, hosts_data({'i1': 'a'}), overwrite=overwrite, instance_id_var='id')
        hand = Host.objects.create(inventory=inventory, name='c', description='by hand')
        run(source, hosts_data({'i1': 'c'}), overwrite=overwrite, instance_id_var='id')
        # the host made by hand is not touched, the other host keeps its name and the import goes on
        assert Host.objects.get(pk=hand.pk).description == 'by hand'
        assert Host.objects.get(pk=hand.pk).instance_id == ''
        assert inventory.hosts.get(instance_id='i1').name == 'a'
        # once the host made by hand is gone, the next import renames
        Host.objects.filter(pk=hand.pk).delete()
        run(source, hosts_data({'i1': 'c'}), overwrite=overwrite, instance_id_var='id')
        assert state(inventory) == [('c', 'i1')]


@pytest.mark.django_db
def test_name_of_host_that_disappears_is_taken_over(inventory, source):
    run(source, hosts_data({'i1': 'a', 'i3': 'c'}), overwrite=True, instance_id_var='id')
    run(source, hosts_data({'i1': 'c'}), overwrite=True, instance_id_var='id')
    assert state(inventory) == [('c', 'i1')]


@pytest.mark.django_db
def test_name_of_host_that_is_kept_without_overwrite(inventory, source):
    run(source, hosts_data({'i1': 'a', 'i3': 'c'}), overwrite=False, instance_id_var='id')
    run(source, hosts_data({'i1': 'c'}), overwrite=False, instance_id_var='id')
    assert state(inventory) == [('a', 'i1'), ('c', 'i3')]


@pytest.mark.django_db
@pytest.mark.parametrize('overwrite_vars', [True, False])
def test_description_null_does_not_stop_the_import(inventory, source, overwrite_vars):
    data = {'_meta': {'hostvars': {'h': {'_awx_description': None}}}, 'g': {'hosts': ['h'], 'vars': {'_awx_description': None}}}
    run(source, data, overwrite=True, overwrite_vars=overwrite_vars)
    assert inventory.hosts.get(name='h').description == 'imported'
    assert inventory.groups.get(name='g').description == 'imported'
    run(source, data, overwrite=True, overwrite_vars=overwrite_vars)
    assert inventory.hosts.count() == 1


@pytest.mark.django_db
def test_circle_of_groups_keeps_every_link(inventory, source):
    data = {'_meta': {'hostvars': {}}, 'a': {'children': ['b'], 'hosts': ['h1']}, 'b': {'children': ['a', 'b'], 'hosts': ['h2']}, 'ungrouped': {}}
    for _ in range(2):
        run(source, data, overwrite=True)
        links = {group.name: sorted(child.name for child in group.children.all()) for group in inventory.groups.all()}
        assert links == {'a': ['b'], 'b': ['a', 'b']}
