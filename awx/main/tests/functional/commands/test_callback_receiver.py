import pytest
import time
from unittest import mock
from uuid import uuid4

from django.db import IntegrityError, OperationalError
from django.test import TransactionTestCase

from awx.main.dispatch.worker.callback import job_stats_wrapup, CallbackBrokerWorker

from awx.main.models.jobs import Job
from awx.main.models.inventory import InventoryUpdate, InventorySource
from awx.main.models.events import InventoryUpdateEvent, JobEvent
from awx.main.models.unified_jobs import UnifiedJob


@pytest.mark.django_db
def test_wrapup_does_not_send_notifications(mocker):
    job = Job.objects.create(status='running')
    assert job.host_status_counts is None
    mock = mocker.patch('awx.main.models.notifications.JobNotificationMixin.send_notification_templates')
    job_stats_wrapup(job.id)
    job.refresh_from_db()
    assert job.host_status_counts == {}
    mock.assert_not_called()


@pytest.mark.django_db
def test_wrapup_does_send_notifications(mocker):
    job = Job.objects.create(status='successful')
    assert job.host_status_counts is None
    mock = mocker.patch('awx.main.models.notifications.JobNotificationMixin.send_notification_templates')
    job_stats_wrapup(job.id)
    job.refresh_from_db()
    assert job.host_status_counts == {}
    mock.assert_called_once_with('succeeded')


class TestCallbackBrokerWorker(TransactionTestCase):
    @pytest.fixture(autouse=True)
    def turn_off_websockets_and_redis(self, fake_redis):
        with mock.patch('awx.main.dispatch.worker.callback.emit_event_detail', lambda *a, **kw: None):
            yield

    def event_create_kwargs(self):
        inventory_update = InventoryUpdate.objects.create(source='file', inventory_source=InventorySource.objects.create(source='file'))
        return dict(inventory_update=inventory_update, created=inventory_update.created)

    def test_flush_with_valid_event(self):
        worker = CallbackBrokerWorker()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), **self.event_create_kwargs())]
        worker.buff = {InventoryUpdateEvent: events}
        worker.flush(force=True)
        assert worker.buff.get(InventoryUpdateEvent, []) == []
        assert InventoryUpdateEvent.objects.filter(uuid=events[0].uuid).count() == 1

    def test_flush_with_invalid_event(self):
        worker = CallbackBrokerWorker()
        kwargs = self.event_create_kwargs()
        events = [
            InventoryUpdateEvent(uuid=str(uuid4()), stdout='good1', **kwargs),
            InventoryUpdateEvent(uuid=str(uuid4()), stdout='bad', counter=-2, **kwargs),
            InventoryUpdateEvent(uuid=str(uuid4()), stdout='good2', **kwargs),
        ]
        worker.buff = {InventoryUpdateEvent: events.copy()}
        worker.flush(force=True)
        assert InventoryUpdateEvent.objects.filter(uuid=events[0].uuid).count() == 1
        assert InventoryUpdateEvent.objects.filter(uuid=events[1].uuid).count() == 0
        assert InventoryUpdateEvent.objects.filter(uuid=events[2].uuid).count() == 1
        assert worker.buff == {InventoryUpdateEvent: [events[1]]}

    def test_duplicate_key_not_saved_twice(self):
        worker = CallbackBrokerWorker()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), **self.event_create_kwargs())]
        worker.buff = {InventoryUpdateEvent: events.copy()}
        worker.flush(force=True)

        # put current saved event in buffer (error case)
        worker.buff = {InventoryUpdateEvent: [InventoryUpdateEvent.objects.get(uuid=events[0].uuid)]}
        worker.last_flush = time.time() - 2.0
        # here, the bulk_create will fail with UNIQUE constraint violation, but individual saves should resolve it
        worker.flush()
        assert InventoryUpdateEvent.objects.filter(uuid=events[0].uuid).count() == 1
        assert worker.buff.get(InventoryUpdateEvent, []) == []

    def test_give_up_on_bad_event(self):
        worker = CallbackBrokerWorker()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), counter=-2, **self.event_create_kwargs())]
        worker.buff = {InventoryUpdateEvent: events.copy()}

        for i in range(5):
            worker.last_flush = time.time() - 2.0
            worker.flush()

        # Could not save, should be logged, and buffer should be cleared
        assert worker.buff.get(InventoryUpdateEvent, []) == []
        assert InventoryUpdateEvent.objects.filter(uuid=events[0].uuid).count() == 0  # sanity

    def test_flush_with_empty_buffer(self):
        worker = CallbackBrokerWorker()
        worker.buff = {InventoryUpdateEvent: []}
        with mock.patch.object(InventoryUpdateEvent.objects, 'bulk_create') as flush_mock:
            worker.flush()
        flush_mock.assert_not_called()

    def test_postgres_invalid_NUL_char(self):
        # In postgres, text fields reject NUL character, 0x00
        # tests use sqlite3 which will not raise an error
        # but we can still test that it is sanitized before saving
        worker = CallbackBrokerWorker()
        kwargs = self.event_create_kwargs()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), stdout="\x00", **kwargs)]
        assert "\x00" in events[0].stdout  # sanity
        worker.buff = {InventoryUpdateEvent: events.copy()}

        with mock.patch.object(InventoryUpdateEvent.objects, 'bulk_create', side_effect=ValueError):
            with mock.patch.object(events[0], 'save', side_effect=ValueError):
                worker.flush(force=True)

            assert "\x00" not in events[0].stdout

            worker.last_flush = time.time() - 2.0
            worker.flush()

            event = InventoryUpdateEvent.objects.get(uuid=events[0].uuid)
            assert "\x00" not in event.stdout

    def perform_with_failing_flush(self, worker, failures, error):
        real_flush = worker.flush
        calls = {'n': 0}

        def flush(force=False):
            calls['n'] += 1
            if calls['n'] <= failures:
                raise error
            return real_flush(force=force)

        with mock.patch.object(worker, 'flush', flush), mock.patch('awx.main.dispatch.worker.callback.time.sleep') as sleep:
            worker.perform_work({'event': 'FLUSH'})
        return calls['n'], sleep

    def test_events_are_kept_while_the_database_is_unavailable(self):
        worker = CallbackBrokerWorker()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), **self.event_create_kwargs())]
        worker.buff = {InventoryUpdateEvent: events.copy()}

        # more failed flushes than the three attempts it used to make
        calls, sleep = self.perform_with_failing_flush(worker, 12, OperationalError('connection refused'))

        assert calls == 13
        assert max(c.args[0] for c in sleep.call_args_list) <= 30  # tries again every few seconds
        assert InventoryUpdateEvent.objects.filter(uuid=events[0].uuid).count() == 1
        assert worker.buff.get(InventoryUpdateEvent, []) == []

    def test_events_are_dropped_after_the_tolerance(self):
        worker = CallbackBrokerWorker()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), **self.event_create_kwargs())]
        worker.buff = {InventoryUpdateEvent: events.copy()}
        clock = iter(range(0, 10000, 100))  # every look at the clock is 100 seconds later

        with mock.patch('awx.main.dispatch.worker.callback.time.monotonic', lambda: next(clock)), self.settings(JOB_EVENT_DB_OUTAGE_TOLERANCE=600):
            calls, _ = self.perform_with_failing_flush(worker, 1000, OperationalError('connection refused'))

        assert 3 <= calls <= 8  # gave up after the tolerance, not before and not never
        assert worker.buff == {}
        assert InventoryUpdateEvent.objects.filter(uuid=events[0].uuid).count() == 0

    def test_the_stats_event_is_not_lost_when_the_database_is_unavailable(self):
        # creating the stats event of a job uses the database at once, before the event is in the buffer
        job = Job.objects.create(name='outage', status='successful')
        body = {'job_id': job.id, 'event': 'playbook_on_stats', 'uuid': str(uuid4()), 'counter': 94, 'event_data': {}, 'stdout': 'PLAY RECAP'}
        real_create = JobEvent.create_from_data
        calls = []

        def create_from_data(**kwargs):
            calls.append(kwargs)
            if len(calls) <= 5:
                raise OperationalError('remaining connection slots are reserved')
            return real_create(**kwargs)

        worker = CallbackBrokerWorker()
        with mock.patch.object(JobEvent, 'create_from_data', create_from_data), mock.patch('awx.main.dispatch.worker.callback.time.sleep') as sleep:
            with mock.patch.object(worker, 'flush'):
                worker.perform_work(body)

        assert len(calls) == 6
        assert max(c.args[0] for c in sleep.call_args_list) <= 30
        assert [e.uuid for e in worker.buff[JobEvent]] == [body['uuid']]

    def test_another_error_of_the_stats_event_is_not_retried(self):
        worker = CallbackBrokerWorker()
        with mock.patch.object(JobEvent, 'create_from_data', side_effect=IntegrityError('duplicate')) as create:
            with mock.patch('awx.main.dispatch.worker.callback.time.sleep') as sleep:
                worker.perform_work({'job_id': 1, 'event': 'playbook_on_stats', 'uuid': str(uuid4())})
        assert create.call_count == 1
        sleep.assert_not_called()

    def test_wrapup_is_repeated_while_the_database_is_unavailable(self):
        job = Job.objects.create(name='wrapup', status='successful')
        real_get = UnifiedJob.objects.select_for_update
        calls = []

        def select_for_update(*args, **kwargs):
            calls.append(1)
            if len(calls) <= 3:
                raise OperationalError('connection refused')
            return real_get(*args, **kwargs)

        with mock.patch.object(UnifiedJob.objects, 'select_for_update', select_for_update), mock.patch('awx.main.dispatch.worker.callback.time.sleep'):
            job_stats_wrapup(job.id)
        job.refresh_from_db()
        assert job.host_status_counts == {}  # not None: the events count as processed

    def test_an_error_that_is_not_a_database_error_is_not_retried_for_long(self):
        worker = CallbackBrokerWorker()
        events = [InventoryUpdateEvent(uuid=str(uuid4()), **self.event_create_kwargs())]
        worker.buff = {InventoryUpdateEvent: events.copy()}

        calls, _ = self.perform_with_failing_flush(worker, 1000, RuntimeError('bug'))

        assert calls == CallbackBrokerWorker.MAX_RETRIES + 1
        assert worker.buff == {}
