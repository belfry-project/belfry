import re
from unittest import mock

import pytest
from django.db import DataError

from awx.main.models import Inventory
from awx.main.tasks.system import update_host_smart_inventory_memberships
from awx.main.utils.fact_search import NUMBER_RE


@pytest.mark.parametrize('value, ok', [('2.5', True), ('3e5', True), ('-7', True), ('1e999', False), ('9' * 400, False), ('1.' + '9' * 400, False)])
def test_number_guard_only_accepts_values_that_fit_a_float(value, ok):
    assert bool(re.match(NUMBER_RE, value)) is ok


@pytest.mark.django_db
def test_one_failing_smart_inventory_does_not_stop_the_others(organization):
    first = Inventory.objects.create(name='a-smart', kind='smart', host_filter='name=x', organization=organization)
    second = Inventory.objects.create(name='b-smart', kind='smart', host_filter='name=y', organization=organization)
    calls = []

    def fake(inv):
        calls.append(inv.pk)
        if inv.pk == first.pk:
            raise DataError('out of range for type double precision')
        return False

    with mock.patch('awx.main.tasks.system.update_smart_memberships_for_inventory', side_effect=fake):
        update_host_smart_inventory_memberships()
    assert set(calls) == {first.pk, second.pk}
