import asyncio
from unittest import mock

import pytest

from awx.main.access import consumer_access, ProjectUpdateAccess, InventoryUpdateAccess, SystemJobAccess
from awx.main.consumers import EventConsumer, XRF_KEY
from awx.main.models import ProjectUpdate, InventoryUpdate


@pytest.mark.parametrize(
    'group, cls', [('project_update_events', ProjectUpdateAccess), ('inventory_update_events', InventoryUpdateAccess), ('system_job_events', SystemJobAccess)]
)
def test_update_event_groups_have_an_access_class(group, cls):
    assert consumer_access(group) is cls


def _consumer(user):
    consumer = EventConsumer()
    consumer.scope = {'user': user, 'session': {XRF_KEY: 'tok'}, 'cookies': {}}
    consumer.channel_name = 'chan'
    consumer.channel_layer = mock.MagicMock()
    consumer.channel_layer.group_add = mock.AsyncMock()
    consumer.channel_layer.group_discard = mock.AsyncMock()
    consumer.channel_layer.group_send = mock.AsyncMock()
    consumer.send_json = mock.AsyncMock()
    return consumer


def _subscribe(consumer, groups, can_see):
    with mock.patch.object(EventConsumer, 'user_can_see_object_id', new=mock.AsyncMock(return_value=can_see)) as check:
        asyncio.run(consumer.receive_json({'xrftoken': 'tok', 'groups': groups}))
    return check


def _joined(consumer):
    return {c.args[0] for c in consumer.channel_layer.group_add.call_args_list}


def test_unknown_group_is_refused():
    consumer = _consumer(mock.MagicMock())
    _subscribe(consumer, {'something_else': [1], 'job_events': [3]}, True)
    assert _joined(consumer) == {'job_events-3'}


def test_update_group_needs_read_access():
    consumer = _consumer(mock.MagicMock())
    check = _subscribe(consumer, {'inventory_update_events': [5]}, False)
    assert check.called and _joined(consumer) == set()
    consumer = _consumer(mock.MagicMock())
    _subscribe(consumer, {'inventory_update_events': [5]}, True)
    assert _joined(consumer) == {'inventory_update_events-5'}


def test_global_groups_still_work():
    consumer = _consumer(mock.MagicMock())
    _subscribe(consumer, {'jobs': ['status_changed'], 'control': ['limit_reached_1']}, True)
    assert _joined(consumer) == {'jobs-status_changed', 'control-limit_reached_1'}


@pytest.mark.django_db
def test_access_classes_hide_updates_of_other_organizations(alice, project, inventory_source):
    pu = ProjectUpdate.objects.create(project=project)
    iu = InventoryUpdate.objects.create(inventory_source=inventory_source, source='ec2')
    for cls, obj in ((ProjectUpdateAccess, pu), (InventoryUpdateAccess, iu)):
        assert not cls(alice).get_queryset().filter(pk=obj.pk).exists()
