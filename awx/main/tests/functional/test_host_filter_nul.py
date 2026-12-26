import pytest
from django.db import connection

from awx.api.versioning import reverse
from awx.main.models import Host, Inventory
from awx.main.utils.filters import SmartFilter
from awx.main.tasks.system import update_host_smart_inventory_memberships, update_smart_memberships_for_inventory


@pytest.mark.django_db
def test_smart_inventory_with_encoded_nul_in_host_filter_is_refused(post, admin_user, organization):
    r = post(
        reverse('api:inventory_list'),
        {'name': 'smart', 'kind': 'smart', 'organization': organization.pk, 'host_filter': 'name=a%00b'},
        admin_user,
        expect=400,
    )
    assert 'NUL' in str(r.data['host_filter'])


@pytest.mark.django_db
def test_smart_inventory_with_nul_in_host_filter_is_refused(post, admin_user, organization):
    post(
        reverse('api:inventory_list'), {'name': 'smart', 'kind': 'smart', 'organization': organization.pk, 'host_filter': 'name=a\x00b'}, admin_user, expect=400
    )


@pytest.mark.django_db
def test_nul_in_host_filter_query_parameter_is_refused(get, admin_user):
    get(reverse('api:host_list'), admin_user, QUERY_STRING='host_filter=name%3Da%00b', expect=400)


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='the hosts of a smart inventory need PostgreSQL')
def test_nul_in_a_filter_that_is_in_use_does_not_stop_jobs(organization):
    inventory = Inventory.objects.create(name='plain', organization=organization)
    Host.objects.create(name='match', inventory=inventory)
    smart = Inventory.objects.create(name='smart', kind='smart', host_filter='name=match', organization=organization)
    assert list(smart.hosts.values_list('name', flat=True)) == ['match']
    assert update_smart_memberships_for_inventory(smart) is True
    # the database cannot store such a filter, but an inventory object can have one in memory
    smart.host_filter = 'name=a\x00b'
    assert update_smart_memberships_for_inventory(smart) is True  # memberships of the other filter are removed, nothing fails
    assert smart.hosts.count() == 0
    smart.host_filter = 'name=match'
    update_host_smart_inventory_memberships()
    assert Inventory.objects.get(pk=smart.pk).hosts.count() == 1


@pytest.mark.parametrize('filter_string', ['name=a\x00b', 'ansible_facts__a=x\x00', '"name"="a\x00"'])
def test_nul_in_host_filter_is_refused(filter_string):
    with pytest.raises(RuntimeError, match='NUL'):
        SmartFilter.query_from_string(filter_string)
