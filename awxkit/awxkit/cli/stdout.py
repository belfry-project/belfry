# -*- coding: utf-8 -*-
from __future__ import print_function

import sys

import time

from .utils import cprint, color_enabled, STATUS_COLORS
from awxkit.config import config
from awxkit.utils import to_str


# Exit code of the awx command when --action-timeout ran out before the job finished
# (0 is success, 1 failed, 2 canceled).
TIMEOUT_RC = 3

# Events and workflow nodes are read in pages of this size, never all at once.
PAGE_SIZE = 200


def _pages(get, payload):
    """Yield the lists of results of every page of a list endpoint, one page at a time."""
    page = 1
    while True:
        data = get(page=page, page_size=PAGE_SIZE, **payload).json
        yield data.results
        if not data.get('next'):
            return
        page += 1


def _timed_out(response, action_timeout, status):
    message = 'Timed out after {} seconds waiting for {} {} (status: {}). The job keeps running on the server.'.format(
        action_timeout, response.type.replace('_', ' '), response.id, status
    )
    cprint(message, 'red', file=sys.stderr)
    response.timed_out = True


def monitor_workflow(response, session, print_stdout=True, action_timeout=None, interval=5):
    get = response.url.get
    payload = {
        'order_by': 'finished',
        'unified_job_node__workflow_job': response.id,
    }

    def fetch(seen):
        results = []
        page = 1
        while True:
            data = response.connection.get(f"{config.api_base_path}v2/unified_jobs", dict(payload, page=page, page_size=PAGE_SIZE)).json()
            results.extend(data['results'])
            if not data.get('next'):
                break
            page += 1

        # erase lines we've previously printed
        if print_stdout and sys.stdout.isatty():
            for _ in seen:
                sys.stdout.write('\x1b[1A')
                sys.stdout.write('\x1b[2K')

        for result in results:
            result['name'] = to_str(result['name'])
            if print_stdout:
                print(' ↳ {id} - {name} '.format(**result), end='')
                status = result['status']
                if color_enabled():
                    color = STATUS_COLORS.get(status, 'white')
                    cprint(status, color)
                else:
                    print(status)
                seen.add(result['id'])

    if print_stdout:
        cprint('------Starting Standard Out Stream------', 'red')

    if print_stdout:
        print('Launching {}...'.format(to_str(get().json.name)))

    started = time.time()
    seen = set()
    timed_out = False
    while True:
        if action_timeout and time.time() - started > action_timeout:
            timed_out = True
            break

        if sys.stdout.isatty():
            # if this is a tty-like device, we can send ANSI codes
            # to draw an auto-updating view
            # otherwise, just wait for the job to finish and print it *once*
            # all at the end
            fetch(seen)

        time.sleep(max(2.5, interval))
        json = get().json
        if json.finished:
            fetch(seen)
            break
    status = get().json.status
    if timed_out:
        _timed_out(response, action_timeout, status)
    if print_stdout:
        cprint('------End of Standard Out Stream--------\n', 'red')
    return status


def monitor(response, session, print_stdout=True, action_timeout=None, interval=5):
    get = response.url.get
    payload = {'order_by': 'start_line,counter', 'no_truncate': True}
    if response.type == 'job':
        events = response.related.job_events.get
    else:
        events = response.related.events.get

    def fetch(next_line, printed, final):
        """Print the events from line next_line on, in order. Returns the next line to print and the ids
        of the events already printed at that line (an event is never printed twice)."""
        for results in _pages(events, dict(payload, start_line__gte=next_line)):
            for result in results:
                start = result['start_line']
                if start > next_line:
                    if not final:
                        # This event is a line from _later_ in the stdout, which means that the events
                        # did not arrive in order: wait until the prior lines have arrived.
                        return next_line, printed
                    next_line, printed = start, set()  # no more events will arrive: do not lose the rest
                if start < next_line or result['id'] in printed:
                    continue
                stdout = to_str(result.get('stdout'))
                if stdout and print_stdout:
                    print(stdout)
                printed.add(result['id'])
                if result['end_line'] > next_line:
                    next_line, printed = result['end_line'], set()
        return next_line, printed

    if print_stdout:
        cprint('------Starting Standard Out Stream------', 'red')

    started = time.time()
    next_line, printed = 0, set()
    timed_out = False
    while True:
        # Read the state of the job before the events: when the job is done then, the events that
        # we read next are all of them, however long the job took between two polls.
        json = get().json
        done = json.event_processing_finished is True or json.status in ('error', 'canceled')
        if json.get('event_processing_finished') is None and json.finished:
            done = True
        next_line, printed = fetch(next_line, printed, final=done)
        if done:
            break
        if action_timeout and time.time() - started > action_timeout:
            timed_out = True
            break
        time.sleep(max(2.5, interval))
    status = get().json.status
    if timed_out:
        _timed_out(response, action_timeout, status)
    if print_stdout:
        cprint('------End of Standard Out Stream--------\n', 'red')
    return status
