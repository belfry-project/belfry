"""Whatever is saved in the settings of external logging, the rsyslog configuration keeps its shape: one action, parameters as typed."""

import logging
import re

import pytest
from django.conf import settings

from awx.main.tests.functional.api.test_settings import _mock_logging_defaults
from awx.main.utils.external_logging import construct_rsyslog_conf_template

PRINTABLE = ''.join(chr(c) for c in range(32, 127))


def parse_string(text, pos):
    """Read a double quoted rsyslog string that starts at text[pos]; returns (value, position after it). Escapes: backslash and quote."""
    assert text[pos] == '"'
    pos += 1
    out = []
    while True:
        char = text[pos]
        if char == '\\':
            out.append(text[pos + 1])
            pos += 2
        elif char == '"':
            return ''.join(out), pos + 1
        else:
            assert char != '\n', 'a string must not run over a line'
            out.append(char)
            pos += 1


def parse_action(line):
    """The parameters of `action(...)` as an ordered list of (name, value). Anything that is not `name="value"` fails."""
    assert line.startswith('action(') and line.endswith(')'), line
    body, pos, params = line[len('action(') : -1], 0, []
    while pos < len(body):
        match = re.compile(r'([A-Za-z.]+)=').match(body, pos)
        assert match, f'unexpected text at {pos}: {body[pos : pos + 30]!r}'
        value, pos = parse_string(body, match.end())
        params.append((match.group(1), value))
        if pos < len(body):
            assert body[pos] == ' ', body[pos:]
            pos += 1
    return params


def make_settings(**values):
    mock_settings, _ = _mock_logging_defaults()
    mock_settings.LOGGING = getattr(settings, 'LOGGING')
    mock_settings.LOG_AGGREGATOR_ENABLED = True
    mock_settings.LOG_AGGREGATOR_TYPE = 'other'
    mock_settings.LOG_AGGREGATOR_RSYSLOGD_ERROR_LOG_FILE = ''
    for key, value in values.items():
        setattr(mock_settings, key, value)
    return mock_settings


def build(**values):
    return construct_rsyslog_conf_template(make_settings(**values))


def actions(conf):
    """Every statement of the configuration: nothing but the known lines may exist, and exactly one action sends logs."""
    lines = conf.split('\n')
    known = ('$WorkDirectory', '$MaxMessageSize', '$IncludeConfig', 'module(load=', 'input(type="imuxsock"', 'template(name="awx"', 'action(')
    assert all(line.startswith(known) for line in lines), lines
    return [parse_action(line) for line in lines if line.startswith('action(')]


def is_off(conf):
    return actions(conf) == [[('type', 'omfile'), ('file', '/dev/null')]]


class TestValuesStayValues:
    @pytest.mark.parametrize('protocol', ['https', 'tcp'])
    def test_every_printable_character_in_a_password(self, protocol):
        conf = build(LOG_AGGREGATOR_PROTOCOL='https', LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_USERNAME='u', LOG_AGGREGATOR_PASSWORD=PRINTABLE)
        (action,) = actions(conf)
        assert dict(action)['pwd'] == PRINTABLE

    @pytest.mark.parametrize('password', ['a\\', '\\"', '"', 'x" queue.type="Direct', '\\\\" evil="1', '"}{', '%msg%', "it's", '$x', 'a b'])
    def test_hard_passwords(self, password):
        (action,) = actions(build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_USERNAME='u', LOG_AGGREGATOR_PASSWORD=password))
        assert dict(action)['pwd'] == password
        assert [name for name, _ in action].count('pwd') == 1

    def test_splunk_token_keeps_its_value(self):
        (action,) = actions(build(LOG_AGGREGATOR_TYPE='splunk', LOG_AGGREGATOR_HOST='splunk.example.org', LOG_AGGREGATOR_PASSWORD='a"b\\'))
        assert dict(action)['httpheadervalue'] == 'Splunk a"b\\'

    def test_username_with_quote_and_backslash(self):
        (action,) = actions(build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_USERNAME='dom\\user"x', LOG_AGGREGATOR_PASSWORD='p'))
        assert dict(action)['uid'] == 'dom\\user"x'

    def test_spool_folder_with_quote_and_backslash(self, tmp_path):
        folder = tmp_path / 'sp"ool\\x'
        folder.mkdir()
        (action,) = actions(build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_MAX_DISK_USAGE_PATH=str(folder)))
        assert dict(action)['queue.spoolDirectory'] == str(folder)

    def test_error_log_file_with_quote(self):
        (action,) = actions(build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_RSYSLOGD_ERROR_LOG_FILE='/var/log/a"b.err'))
        assert dict(action)['errorfile'] == '/var/log/a"b.err'

    def test_host_with_quote_is_refused_not_escaped(self):
        assert is_off(build(LOG_AGGREGATOR_PROTOCOL='tcp', LOG_AGGREGATOR_PORT=514, LOG_AGGREGATOR_HOST='a" queue.type="Direct'))
        assert is_off(build(LOG_AGGREGATOR_HOST='https://a"b/'))


class TestRefusedValues:
    @pytest.mark.parametrize(
        'values',
        [
            {'LOG_AGGREGATOR_HOST': 'logs.example.org\naction(type="omprog" binary="/bin/sh")'},
            {'LOG_AGGREGATOR_PROTOCOL': 'tcp', 'LOG_AGGREGATOR_PORT': 514, 'LOG_AGGREGATOR_HOST': 'h\naction(type="omprog" binary="/bin/sh")'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_USERNAME': 'u\naction(type="omprog" binary="/bin/sh")', 'LOG_AGGREGATOR_PASSWORD': 'p'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_USERNAME': 'u', 'LOG_AGGREGATOR_PASSWORD': 'p\r\naction(type="omprog")'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_MAX_DISK_USAGE_PATH': '/tmp\naction(type="omprog")'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_PORT': 0},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_PORT': 65536},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_PORT': '80" x="1'},
            {'LOG_AGGREGATOR_PROTOCOL': 'udp"x', 'LOG_AGGREGATOR_PORT': 514, 'LOG_AGGREGATOR_HOST': 'logs.example.org'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_TCP_TIMEOUT': '5" x="1'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_ACTION_QUEUE_SIZE': 'many'},
            {'LOG_AGGREGATOR_HOST': 'logs.example.org', 'LOG_AGGREGATOR_ACTION_MAX_DISK_USAGE_GB': '1g" x="1'},
        ],
    )
    def test_an_old_saved_value_that_is_not_valid_leaves_logging_off(self, values, caplog):
        with caplog.at_level(logging.ERROR, logger='awx.main.utils.external_logging'):
            conf = build(**values)
        assert is_off(conf)
        assert 'External logging is switched off because saved settings are not valid' in caplog.text
        assert 'omprog' not in caplog.text and 'LOG_AGGREGATOR' in caplog.text

    def test_the_message_never_holds_a_value(self, caplog):
        with caplog.at_level(logging.ERROR, logger='awx.main.utils.external_logging'):
            build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_USERNAME='u', LOG_AGGREGATOR_PASSWORD='sec\nret')
        assert 'sec' not in caplog.text

    def test_nothing_is_checked_while_logging_is_off(self):
        assert is_off(build(LOG_AGGREGATOR_ENABLED=False, LOG_AGGREGATOR_HOST='a\nb', LOG_AGGREGATOR_PORT='x', LOG_AGGREGATOR_ACTION_QUEUE_SIZE='many'))


class TestValidValues:
    @pytest.mark.parametrize('port', [1, 514, 65535, '8080'])
    def test_ports(self, port):
        (action,) = actions(build(LOG_AGGREGATOR_PROTOCOL='tcp', LOG_AGGREGATOR_PORT=port, LOG_AGGREGATOR_HOST='logs.example.org'))
        assert dict(action)['port'] == str(port)

    @pytest.mark.parametrize(
        'host, target',
        [('::1', '::1'), ('[::1]', '::1'), ('fe80::1', 'fe80::1'), ('10.1.2.3', '10.1.2.3'), ('syslog_1.corp-x.example.org', 'syslog_1.corp-x.example.org')],
    )
    def test_hosts_of_tcp_and_udp(self, host, target):
        (action,) = actions(build(LOG_AGGREGATOR_PROTOCOL='udp', LOG_AGGREGATOR_PORT=514, LOG_AGGREGATOR_HOST=host))
        assert dict(action)['target'] == target

    @pytest.mark.parametrize('host, written', [('b\u00fccher.example.org', 'xn--bcher-kva.example.org'), ('syslog.\u4f8b\u3048.jp', 'syslog.xn--r8jz45g.jp')])
    def test_a_host_name_with_letters_outside_ascii_is_written_in_idna_form(self, host, written):
        (action,) = actions(build(LOG_AGGREGATOR_PROTOCOL='tcp', LOG_AGGREGATOR_PORT=514, LOG_AGGREGATOR_HOST=host))
        assert dict(action)['target'] == written
        (action,) = actions(build(LOG_AGGREGATOR_HOST='https://' + host + ':8443/x'))
        assert dict(action)['server'] == written
        from awx.main.utils.external_logging import logging_problems

        assert logging_problems({'LOG_AGGREGATOR_HOST': host, 'LOG_AGGREGATOR_PROTOCOL': 'tcp'}) == {}

    @pytest.mark.parametrize(
        'host, server, port, https',
        [
            ('https://[2001:db8::1]:8443/x', '[2001:db8::1]', '8443', 'on'),
            ('[2001:db8::1]', '[2001:db8::1]', '443', 'on'),
            ('http://logs.example.org:8080/inputs/abc', 'logs.example.org', '8080', 'off'),
            ('logs.example.org', 'logs.example.org', '443', 'on'),
        ],
    )
    def test_hosts_of_https(self, host, server, port, https):
        (action,) = actions(build(LOG_AGGREGATOR_HOST=host))
        assert (dict(action)['server'], dict(action)['serverport'], dict(action)['usehttps']) == (server, port, https)

    def test_folder_that_cannot_be_written_falls_back(self, tmp_path):
        for folder in (str(tmp_path / 'missing'), '/proc', 'relative/folder'):
            (action,) = actions(build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_MAX_DISK_USAGE_PATH=folder))
            assert dict(action)['queue.spoolDirectory'] == '/var/lib/awx'

    def test_folder_that_can_be_written_is_used(self, tmp_path):
        (action,) = actions(build(LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_MAX_DISK_USAGE_PATH=str(tmp_path) + '/'))
        assert dict(action)['queue.spoolDirectory'] == str(tmp_path)


class TestChecksOfTheApi:
    def test_problems_name_the_setting_and_no_value(self):
        from awx.main.utils.external_logging import logging_problems

        problems = logging_problems({'LOG_AGGREGATOR_PORT': 70000, 'LOG_AGGREGATOR_USERNAME': 'x\ny', 'LOG_AGGREGATOR_PASSWORD': 'p"w'})
        assert set(problems) == {'LOG_AGGREGATOR_PORT', 'LOG_AGGREGATOR_USERNAME'}
        assert '70000' not in str(problems) and 'x' not in problems['LOG_AGGREGATOR_USERNAME'].replace('control', '')

    def test_module_exposes_the_helper(self):
        from awx.main.utils import external_logging

        assert external_logging.rsyslog_string('a"b\\') == 'a\\"b\\\\'
