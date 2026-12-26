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


@pytest.fixture
def pending(notification):
    def make(age_minutes, status='pending'):
        from datetime import timedelta
        from django.utils.timezone import now
        from awx.main.models import Notification

        n = Notification.objects.create(notification_template=notification.notification_template, status=status, notification_type='email', subject='s')
        stamp = now() - timedelta(minutes=age_minutes)
        Notification.objects.filter(pk=n.pk).update(created=stamp, modified=stamp)
        return n.pk

    return make


@pytest.fixture
def sends(mocker):
    """Count the real sends: the template's send is replaced, send_notifications and the sweep are the real code."""
    from awx.main.models import NotificationTemplate

    return mocker.patch.object(NotificationTemplate, 'send', return_value=1)


@pytest.mark.django_db
def test_sweep_sends_a_lost_notification_and_leaves_the_others(pending, sends):
    from awx.main.models import Notification
    from awx.main.tasks import system

    lost, fresh, old, done = pending(10), pending(0), pending(5 * 60), pending(10, 'successful')
    system.send_pending_notifications()
    assert sends.call_count == 2
    assert Notification.objects.get(pk=lost).status == 'successful'
    assert Notification.objects.get(pk=fresh).status == 'pending'  # the normal message may still come
    assert Notification.objects.get(pk=old).status == 'successful'  # waited long, is not dropped without a try (see test_notification_sweeper.py)
    assert Notification.objects.get(pk=done).status == 'successful'


@pytest.mark.django_db
def test_late_normal_message_after_the_sweep_does_not_send_again(pending, sends):
    from awx.main.tasks import system

    lost = pending(10)
    system.send_pending_notifications()
    system.send_notifications([lost])
    assert sends.call_count == 1


@pytest.mark.django_db
def test_second_sweep_does_not_send_again(pending, sends):
    from awx.main.tasks import system

    pending(10)
    system.send_pending_notifications()
    system.send_pending_notifications()
    assert sends.call_count == 1


@pytest.mark.django_db
def test_second_item_of_a_list_that_another_run_sent_meanwhile_is_skipped(pending, mocker):
    """The first send is slow; while it runs, another run sends the second item. The first run must not send it again."""
    from awx.main.models import NotificationTemplate
    from awx.main.tasks import system

    first, second = pending(10), pending(10)
    calls = []

    def slow(self, subject, body):
        calls.append(1)
        if len(calls) == 1:
            system.send_notifications([second])  # the other run
        return 1

    mocker.patch.object(NotificationTemplate, 'send', slow)
    system.send_notifications([first, second])
    assert len(calls) == 2  # first and second once each, not three


@pytest.mark.django_db
def test_notification_that_another_task_is_sending_is_skipped(pending, sends, mocker):
    """When the lock of the notification is taken (by a normal message on another node), this run leaves it alone."""
    from contextlib import contextmanager
    from awx.main.models import Notification
    from awx.main.tasks import system

    lost = pending(10)

    @contextmanager
    def taken(*args, **kwargs):
        yield False

    mocker.patch.object(system, 'advisory_lock', taken)
    system.send_pending_notifications()
    sends.assert_not_called()
    assert Notification.objects.get(pk=lost).status == 'pending'


@pytest.mark.django_db
def test_lock_is_per_notification_and_held_while_sending(pending, mocker):
    from contextlib import contextmanager
    from awx.main.models import NotificationTemplate
    from awx.main.tasks import system

    first, second = pending(10), pending(10)
    held = []

    @contextmanager
    def lock(name, wait=True, **kwargs):
        assert wait is False
        held.append(name)
        yield True
        held.remove(name)

    seen = []
    mocker.patch.object(system, 'advisory_lock', lock)
    mocker.patch.object(NotificationTemplate, 'send', lambda self, s, b: seen.append(list(held)) or 1)
    system.send_notifications([first, second])
    assert seen == [[f'send_notification_{first}'], [f'send_notification_{second}']]


def test_pending_notifications_are_scheduled(settings):
    assert 'awx.main.tasks.system.send_pending_notifications' in settings.DISPATCHER_SCHEDULE
