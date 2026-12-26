"""A lookup in an external vault gets a time limit; code that is not in a lookup is not touched. Real sockets, a local server."""

import socket
import threading
import time
from contextlib import contextmanager

import pytest
import requests

from awx.main.utils.external_credentials import lookup_deadline, lookup_time_limit


@contextmanager
def server(delay):
    """Accepts connections and answers each request with 200 after `delay` seconds (a very large delay: never)."""
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(50)
    stop = threading.Event()
    held = []

    def serve():
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _addr = listener.accept()
            except OSError:
                continue
            held.append(conn)
            threading.Thread(target=answer, args=(conn,), daemon=True).start()

    def answer(conn):
        try:
            conn.recv(65536)
            if stop.wait(delay):
                return
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok')
        except OSError:
            pass
        finally:
            conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{listener.getsockname()[1]}/'
    finally:
        stop.set()
        thread.join()
        listener.close()
        for conn in held:
            conn.close()


def timed(fn):
    start = time.monotonic()
    try:
        result = fn()
    except Exception as exc:  # noqa: B902
        result = exc
    return result, time.monotonic() - start


def test_a_vault_that_never_answers_ends_at_the_limit():
    with server(delay=3600) as url:
        with lookup_deadline(1):
            result, took = timed(lambda: requests.get(url, timeout=None))
    assert isinstance(result, requests.exceptions.Timeout)
    assert 0.8 < took < 20


def test_the_smaller_of_its_own_limit_and_the_time_left_is_used():
    with server(delay=3600) as url:
        with lookup_deadline(10):
            _, own_limit_first = timed(lambda: requests.get(url, timeout=0.5))
        with lookup_deadline(1):
            _, deadline_first = timed(lambda: requests.get(url, timeout=(30, 30)))
    assert own_limit_first < 8  # its own limit is 0.5, the lookup has 10
    assert deadline_first < 20  # its own limit is 30, the lookup has 1


def test_retries_together_stay_within_the_limit_and_the_next_send_raises_at_once():
    with server(delay=3600) as url:
        start = time.monotonic()
        with lookup_deadline(1.5):
            errors = [timed(lambda: requests.get(url, timeout=30))[0] for _ in range(4)]  # like the retries of an SDK
        total = time.monotonic() - start
    assert all(isinstance(e, requests.exceptions.Timeout) for e in errors)
    assert total < 20  # each send asks for 30
    assert 'time limit' in str(errors[-1])


def test_a_slow_vault_that_answers_within_the_limit_works():
    with server(delay=1.5) as url:
        with lookup_deadline(10):
            assert requests.get(url, timeout=None).text == 'ok'


def test_threads_do_not_influence_each_other():
    outcome = {}
    with server(delay=2) as slow, server(delay=3600) as hang:

        def in_lookup():
            with lookup_deadline(1):
                outcome['lookup'] = timed(lambda: requests.get(hang, timeout=None))

        def elsewhere():
            outcome['other'] = timed(lambda: requests.get(slow, timeout=None))

        threads = [threading.Thread(target=in_lookup), threading.Thread(target=elsewhere)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert isinstance(outcome['lookup'][0], requests.exceptions.Timeout) and outcome["lookup"][1] < 20
    assert outcome['other'][0].text == 'ok' and outcome['other'][1] > 1.5  # waited as long as it takes, not cut at 1 second


def test_outside_a_lookup_nothing_changes():
    with server(delay=3600) as url:
        result, took = timed(lambda: requests.get(url, timeout=0.5))
    assert isinstance(result, requests.exceptions.ReadTimeout) and took < 20


def test_the_deadline_is_gone_after_the_lookup():
    with server(delay=1) as url:
        with lookup_deadline(10):
            pass
        assert requests.get(url, timeout=None).text == 'ok'


@pytest.mark.parametrize('value, expected', [(60, 60), (1, 5), (5, 5), (600, 600), (9999, 600), ('x', 60), (None, 60)])
def test_the_limit_stays_between_5_and_600_seconds(settings, value, expected):
    settings.CREDENTIAL_LOOKUP_TIME_LIMIT = value
    assert lookup_time_limit() == expected


def test_the_web_test_is_stopped_before_the_web_server_does(settings):
    settings.CREDENTIAL_LOOKUP_TIME_LIMIT = 600
    assert lookup_time_limit(maximum=100) == 100
    settings.CREDENTIAL_LOOKUP_TIME_LIMIT = 30
    assert lookup_time_limit(maximum=100) == 30
