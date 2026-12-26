import pytest

from awxkit.cli import stdout as cli_stdout
from awxkit.cli.custom import Launchable, TIMEOUT_RC


class AttrDict(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)


class Clock:
    """Time that only moves when the monitor sleeps."""

    def __init__(self):
        self.now = 1000.0
        self.sleeps = 0

    def sleep(self, seconds):
        self.now += seconds
        self.sleeps += 1

    def time(self):
        return self.now


class FakeJob:
    """A job whose events show up over time, like the API: the events endpoint pages, filters on start_line__gte and orders."""

    type = 'job'
    id = 5

    def __init__(self, clock, events, appear_per_poll=None, finish_at_poll=0):
        self.clock = clock
        self.events = events  # list of dicts, in the order they arrive
        self.appear_per_poll = appear_per_poll or len(events)
        self.finish_at_poll = finish_at_poll
        self.requests = []
        self.url = type('U', (), {'get': self._get_job})()
        self.related = AttrDict(job_events=type('E', (), {'get': self._get_events})())

    def _visible(self):
        count = self.appear_per_poll * (self.clock.sleeps + 1)
        if self._finished():
            count = len(self.events)
        return self.events[:count]

    def _finished(self):
        return self.clock.sleeps >= self.finish_at_poll

    def _get_job(self, **kwargs):
        done = self._finished()
        return type('R', (), {'json': AttrDict(status='successful' if done else 'running', event_processing_finished=done, finished=bool(done), name='job')})()

    def _get_events(self, **kwargs):
        self.requests.append(kwargs)
        rows = [e for e in self._visible() if e['start_line'] >= kwargs.get('start_line__gte', 0)]
        rows.sort(key=lambda e: (e['start_line'], e['counter']))
        size, page = kwargs['page_size'], kwargs['page']
        chunk = rows[(page - 1) * size : page * size]
        has_next = len(rows) > page * size
        return type('R', (), {'json': AttrDict(results=[AttrDict(e) for e in chunk], next='more' if has_next else None)})()


def make_events(count):
    return [{'id': i + 1, 'counter': i + 1, 'start_line': i, 'end_line': i + 1, 'stdout': 'LINE %d' % i} for i in range(count)]


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(cli_stdout.time, 'sleep', c.sleep)
    monkeypatch.setattr(cli_stdout.time, 'time', c.time)
    return c


def lines(capsys):
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith('LINE')]


def test_finished_job_with_thousands_of_events_prints_all_in_order_once(clock, capsys):
    job = FakeJob(clock, make_events(2500))
    status = cli_stdout.monitor(job, None, interval=1)
    assert status == 'successful'
    assert lines(capsys) == ['LINE %d' % i for i in range(2500)]
    assert max(r['page_size'] for r in job.requests) <= cli_stdout.PAGE_SIZE  # never everything at once


def test_job_that_ends_between_two_polls_does_not_lose_the_end(clock, capsys):
    job = FakeJob(clock, make_events(1000), appear_per_poll=100, finish_at_poll=3)
    cli_stdout.monitor(job, None, interval=1)
    assert lines(capsys) == ['LINE %d' % i for i in range(1000)]


def test_events_that_arrive_out_of_order_are_printed_in_order_without_doubles(clock, capsys):
    events = make_events(10)
    events[2], events[3] = events[3], events[2]  # line 3 arrives before line 2
    events.insert(0, {'id': 99, 'counter': 0, 'start_line': 0, 'end_line': 0, 'stdout': ''})  # an event without output
    job = FakeJob(clock, events, appear_per_poll=4, finish_at_poll=5)
    cli_stdout.monitor(job, None, interval=1)
    assert lines(capsys) == ['LINE %d' % i for i in range(10)]


def test_wait_does_not_print_the_output(clock, capsys):
    job = FakeJob(clock, make_events(5))
    cli_stdout.monitor(job, None, print_stdout=False, interval=1)
    assert lines(capsys) == []


def test_action_timeout_gives_a_message_and_its_own_exit_code(clock, capsys):
    job = FakeJob(clock, make_events(5), finish_at_poll=10**6)
    status = cli_stdout.monitor(job, None, print_stdout=False, action_timeout=10, interval=2.5)
    assert status == 'running'
    assert job.timed_out is True
    assert 'Timed out after 10 seconds' in capsys.readouterr().err


def test_launch_gives_the_timeout_exit_code(monkeypatch):
    import awxkit.cli.custom as custom

    monkeypatch.setattr(custom, 'monitor', lambda response, session, **kw: setattr(response, 'timed_out', True) or 'running')
    launch = Launchable.__new__(Launchable)
    launch.page = AttrDict(connection=AttrDict(session=None))
    response = AttrDict()
    response.type = 'job'
    response.json = {}
    launch.monitor(response, wait=True, action_timeout=1)
    assert getattr(response, 'rc', None) == TIMEOUT_RC
    assert TIMEOUT_RC not in (0, 1, 2)
