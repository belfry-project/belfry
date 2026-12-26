"""The sweeper of notifications that were never picked up: fair to every destination, nothing dropped without a try, linked to its job."""

from datetime import timedelta
from unittest import mock

import pytest
from django.utils.timezone import now

from awx.main.models import Notification, NotificationTemplate
from awx.main.tasks import system


@pytest.fixture
def destination(organization):
    def make(name):
        return NotificationTemplate.objects.create(
            name=name,
            organization=organization,
            notification_type='webhook',
            notification_configuration=dict(url='http://example.org', http_method='POST', username='', password='', headers={}),
        )

    return make


@pytest.fixture
def waiting():
    def make(template, age_minutes):
        n = Notification.objects.create(notification_template=template, status='pending', notification_type='webhook', subject=f'{template.name}-{age_minutes}')
        stamp = now() - timedelta(minutes=age_minutes)
        Notification.objects.filter(pk=n.pk).update(created=stamp, modified=stamp)
        return n.pk

    return make


@pytest.fixture
def sent():
    """The destinations are replaced (send of the template): `dead` ones raise, like a destination that does not answer."""
    calls, dead = [], set()

    def send(self, subject, body):
        calls.append(subject)
        if self.name in dead:
            raise RuntimeError('the destination did not answer in time')
        return 1

    with mock.patch.object(NotificationTemplate, 'send', send):
        yield calls, dead


@pytest.mark.django_db
def test_healthy_destinations_go_before_the_rest_of_a_dead_one(destination, waiting, sent):
    calls, dead = sent
    a, b = destination('a'), destination('b')
    dead.add('a')
    for age in (50, 40, 30):  # the dead destination has the oldest notifications
        waiting(a, age)
    for age in (20, 15):
        waiting(b, age)

    system.send_pending_notifications()

    assert calls == ['a-50', 'b-20', 'b-15', 'a-40', 'a-30']
    assert set(Notification.objects.filter(notification_template=b).values_list('status', flat=True)) == {'successful'}
    assert set(Notification.objects.filter(notification_template=a).values_list('status', flat=True)) == {'failed'}


@pytest.mark.django_db
def test_a_dead_destination_is_only_tried_again_when_no_healthy_one_is_left(destination, waiting, sent):
    calls, dead = sent
    a, b, c = destination('a'), destination('b'), destination('c')
    dead.update({'a', 'b'})
    for age in (55, 45, 35):
        waiting(a, age)
        waiting(b, age - 1)
    for age in (30, 20, 10, 5):
        waiting(c, age)
    system.send_pending_notifications()
    # round one: one of each (a and b fail), then everything of c, only then the rest of the dead ones
    assert calls[:3] == ['a-55', 'b-54', 'c-30'] and calls[3:6] == ['c-20', 'c-10', 'c-5']
    assert sorted(calls[6:]) == ['a-35', 'a-45', 'b-34', 'b-44']


@pytest.mark.django_db
def test_every_destination_is_tried_once_per_round(destination, waiting, sent):
    calls, _dead = sent
    a, b, c = destination('a'), destination('b'), destination('c')
    for template in (a, b, c):
        waiting(template, 30)
        waiting(template, 20)
    system.send_pending_notifications()
    assert [c_[0] for c_ in calls[:3]] == ['a', 'b', 'c']  # round one: one of each
    assert len(calls) == 6


@pytest.mark.django_db
def test_notification_that_waited_long_is_sent_after_the_newer_ones(destination, waiting, sent):
    calls, _dead = sent
    a, b = destination('a'), destination('b')
    waiting(a, 5 * 60)  # five hours
    waiting(b, 10)
    system.send_pending_notifications()
    assert calls == ['b-10', 'a-300']
    assert not Notification.objects.filter(status='pending', notification_template__in=[a, b]).exists()


@pytest.mark.django_db
def test_notification_that_waited_more_than_a_day_is_marked_failed_with_the_reason(destination, waiting, sent):
    calls, _dead = sent
    a = destination('a')
    ancient = waiting(a, 25 * 60)
    system.send_pending_notifications()
    assert calls == []
    notification = Notification.objects.get(pk=ancient)
    assert notification.status == 'failed' and 'Not sent' in notification.error and 'hours' in notification.error


@pytest.mark.django_db
def test_when_the_time_is_up_the_rest_stays_pending_for_the_next_sweep(destination, waiting, sent):
    calls, _dead = sent
    a = destination('a')
    for age in (30, 20, 10):
        waiting(a, age)
    clock = iter([0, 0, 0, 0, 1_000_000, 1_000_000, 1_000_000, 1_000_000])  # the budget is gone after the first send
    with mock.patch.object(system.time, 'monotonic', lambda: next(clock)):
        system.send_pending_notifications()
    assert len(calls) == 1
    assert Notification.objects.filter(status='pending').count() == 2
    system.send_pending_notifications()  # the next sweep takes the rest
    assert len(calls) == 3
