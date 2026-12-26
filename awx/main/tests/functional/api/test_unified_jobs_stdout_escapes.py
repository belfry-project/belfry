"""Backslashes, tabs and other characters in the output of a job are shown as they are in every format.

The output is read with COPY ... TO STDOUT in text format, which escapes them. The tests that run on SQLite use a stand-in
that writes the same text format, the test with a real COPY needs PostgreSQL.
"""

import json
from unittest import mock

import pytest
from django.db import connection
from django.db.backends.sqlite3.base import SQLiteCursorWrapper

from awx.api.versioning import reverse
from awx.main.models import Job, JobEvent
from awx.main.models.unified_jobs import _decode_copy_rows
from awx.main.tests.functional.api.test_unified_jobs_stdout import _body

EVENTS = [
    'ok line\r\n',
    'C:\\Users\\new\\table x\r\n',
    'a\ttab\r\n',
    '\x1b[0;31mred\x1b[0m \x1b[1;32mgreen\x1b[0m\r\n',
    'h\u00e9llo \u65e5\u672c\u8a9e \U0001f600\r\n',
    'c\x01\x08\x0b\x0c\x7f end\r\n',
    'one\ntwo\n',
    'prog 10%\rprog 20%\r',
    'a\\nb \\\\ \\t \\r\\n end\r\n',
    ('x' * 60000 + '\\' + 'y' * 60000) + '\r\n',
    '{"a": "b\\"c", "p": "C:\\\\dir"}\r\n',
    '\r\n',
]


def copy_text(value):
    """What COPY ... TO STDOUT writes for one row: the escaped text and the line break that ends the row."""
    for char, escaped in (('\\', '\\\\'), ('\b', '\\b'), ('\f', '\\f'), ('\n', '\\n'), ('\r', '\\r'), ('\t', '\\t'), ('\v', '\\v')):
        value = value.replace(char, escaped)
    return value + '\n'


def expected_output(events):
    """The events as they are, with a line break after each one and CRLF written as a line break."""
    return ''.join(e.replace('\r\n', '\n') + '\n' for e in events)


class SqliteTextCopy:
    def __init__(self, rows):
        self.rows = [memoryview(copy_text(row).encode()) for row in rows]

    def read(self):
        return self.rows.pop(0) if self.rows else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


@pytest.fixture
def job_with_events(settings, tmp_path):
    settings.JOBOUTPUT_ROOT = str(tmp_path)
    job = Job()
    job.save()
    if connection.vendor == 'postgresql':
        from awx.main.utils.common import create_partition

        create_partition('main_jobevent', start=job.created)
    for i, stdout in enumerate(EVENTS):
        JobEvent(job=job, job_created=job.created, stdout=stdout, start_line=i, end_line=i + 1, event='runner_on_ok', counter=i + 1).save()
    if connection.vendor != 'postgresql':
        with mock.patch.object(SQLiteCursorWrapper, 'copy', lambda self, sql, params=None: SqliteTextCopy(EVENTS), create=True):
            yield job
    else:
        yield job


def fetch(get, admin, job, fmt):
    return _body(get(reverse('api:job_stdout', kwargs={'pk': job.pk}) + f'?format={fmt}', user=admin, expect=200)).decode()


@pytest.mark.django_db
@pytest.mark.parametrize('fmt', ['ansi', 'ansi_download'])
def test_ansi_formats_show_the_output_as_it_is(job_with_events, get, admin, fmt):
    assert fetch(get, admin, job_with_events, fmt) == expected_output(EVENTS)


@pytest.mark.django_db
def test_txt_formats_show_backslashes_and_tabs_as_they_are(job_with_events, get, admin):
    for fmt in ('txt', 'txt_download'):
        content = fetch(get, admin, job_with_events, fmt)
        assert 'C:\\Users\\new\\table x\n' in content
        assert 'a\ttab\n' in content
        assert 'a\\nb \\\\ \\t \\r\\n end\n' in content  # text with backslashes in it stays as it is
        assert '{"a": "b\\"c", "p": "C:\\\\dir"}\n' in content
        assert 'red green\n' in content  # colours are still removed
        assert 'one\ntwo\n' in content


@pytest.mark.django_db
def test_json_and_html_show_the_same_text(job_with_events, get, admin):
    content = json.loads(fetch(get, admin, job_with_events, 'json'))['content']
    assert content == expected_output(EVENTS)
    html_page = fetch(get, admin, job_with_events, 'html')
    assert 'C:\\Users\\new\\table x' in html_page
    assert 'C:\\\\Users' not in html_page


def test_text_that_looks_like_a_terminal_escape_does_not_become_one():
    text = 'not escapes: \\x1b[31m \\033[0m \\e[1m \\u001b[0m'
    decoded = _decode_copy_rows(copy_text(text))
    assert decoded == text + '\n'
    assert '\x1b' not in decoded


@pytest.mark.parametrize(
    'text',
    [
        'plain',
        'back\\slash',
        'tab\tend',
        'new\nline',
        'cr\rline',
        'crlf\r\nline',
        'bs\b ff\f vt\v',
        '\\n literal',
        '\\\\\\',
        'trailing\\',
        'u\u00e9 \U0001f600',
    ],
)
def test_decoding_gives_back_what_copy_escaped(text):
    assert _decode_copy_rows(copy_text(text)) == text.replace('\r\n', '\n') + '\n'


def test_decoding_octal_and_hex_escapes_of_the_text_format():
    assert _decode_copy_rows('a\\101\\x42c\n') == 'aABc\n'


def test_decoding_keeps_the_line_break_that_ends_each_row():
    assert _decode_copy_rows(copy_text('one') + copy_text('two\\')) == 'one\ntwo\\\n'


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='needs a real COPY')
def test_real_copy_is_decoded(job_with_events):
    assert job_with_events.result_stdout_raw == expected_output(EVENTS)
