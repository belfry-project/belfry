import pytest

from awx.api.versioning import reverse
from awx.main.models import Inventory, Job


@pytest.fixture
def constructed(organization, inventory):
    constructed = Inventory.objects.create(name='constructed', kind='constructed', organization=organization)
    constructed.input_inventories.add(inventory)
    return constructed


@pytest.mark.django_db
@pytest.mark.parametrize('status', ['pending', 'waiting', 'running'])
def test_input_inventory_cannot_be_deleted_while_job_on_constructed_inventory_is_active(delete, inventory, constructed, admin_user, status):
    Job.objects.create(inventory=constructed, status=status)
    r = delete(reverse('api:inventory_detail', kwargs={'pk': inventory.pk}), admin_user, expect=409)
    assert 'constructed inventory' in str(r.data['error'])
    assert len(r.data['active_jobs']) == 1


@pytest.mark.django_db
def test_input_inventory_can_be_deleted_when_jobs_on_constructed_inventory_are_finished(delete, inventory, constructed, admin_user):
    Job.objects.create(inventory=constructed, status='successful')
    delete(reverse('api:inventory_detail', kwargs={'pk': inventory.pk}), admin_user, expect=202)


@pytest.mark.django_db
def test_host_of_input_inventory_is_not_blocked_by_job_on_constructed_inventory(delete, inventory, constructed, admin_user):
    host = inventory.hosts.create(name='h1')
    Job.objects.create(inventory=constructed, status='running')
    delete(reverse('api:host_detail', kwargs={'pk': host.pk}), admin_user, expect=204)
