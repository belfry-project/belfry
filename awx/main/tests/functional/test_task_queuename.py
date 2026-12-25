"""A web pod that is ready before any task instance is READY must not fail the request that publishes background work."""

import pytest

from awx.main.dispatch import get_task_queuename
from awx.main.models import Instance


@pytest.fixture
def web(monkeypatch, settings):
    monkeypatch.setenv('AWX_COMPONENT', 'web')
    settings.CLUSTER_HOST_ID = 'web-pod'


def make(hostname, state, **kw):
    return Instance.objects.create(hostname=hostname, node_type='control', node_state=state, **kw)


@pytest.mark.django_db
def test_ready_instance_is_used(web):
    make('task-1', 'ready')
    make('task-2', 'installed')
    assert get_task_queuename() == 'task-1'


@pytest.mark.django_db
@pytest.mark.parametrize('state', ['installed', 'unavailable'])
def test_registered_instance_that_is_not_ready_yet_is_used(web, state):
    make('task-1', state)
    assert get_task_queuename() == 'task-1'


@pytest.mark.django_db
def test_instance_that_is_leaving_or_disabled_is_not_used(web):
    make('gone', 'deprovisioning')
    make('off', 'ready', enabled=False)
    assert get_task_queuename() == 'web-pod'


@pytest.mark.django_db
def test_no_instance_at_all_does_not_raise(web, caplog):
    assert get_task_queuename() == 'web-pod'
    assert 'No task instances are READY and Enabled' in caplog.text
