import ipaddress
import logging
import os
import re
import shutil
import tempfile
import urllib.parse as urlparse

from django.conf import settings
from dispatcherd.publish import task

from awx.main.utils.reload import supervisor_service_command

logger = logging.getLogger('awx.main.utils.external_logging')

PROTOCOLS = ('https', 'http', 'tcp', 'udp')
DEFAULT_SPOOL_DIRECTORY = '/var/lib/awx'
_HOSTNAME = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9_]([A-Za-z0-9_-]{0,62}[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]{0,62}[A-Za-z0-9_])?)*\.?$')
_CONTROL_CHARACTER = re.compile(r'[\x00-\x1f\x7f]')


def rsyslog_string(value):
    """The text of `value` as the inside of a double quoted rsyslog string: a backslash or a quote can not end the string.

    Characters that can not be written safely (new line and other control characters) are refused by `logging_problems`
    before a value gets here, so the result is always one line.
    """
    if value is None:
        return ''
    return str(value).replace('\\', '\\\\').replace('"', '\\"')


def _text_problem(value, label, max_length=4096):
    if not isinstance(value, str):
        return f'{label} must be text.'
    if _CONTROL_CHARACTER.search(value):
        return f'{label} must not contain a new line or other control character.'
    if len(value) > max_length:
        return f'{label} is too long.'
    return None


def _whole_number(value, low, high):
    """The number in `value` (a number or text of digits) or None when it is not a whole number from low to high."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,12}', value.strip()):
        value = int(value.strip())
    if isinstance(value, int) and low <= value <= high:
        return value
    return None


def ascii_host(name):
    """The IDNA (punycode) form of a host name with letters outside ASCII; the text itself for anything else. None when it can not be made."""
    try:
        return name.encode('idna').decode('ascii')
    except UnicodeError:
        return None


def host_problem(host):
    """Is `host` a host name or an IP address (IPv4, IPv6 with or without brackets)? Returns the reason when it is not."""
    problem = _text_problem(host, 'The host')
    if problem:
        return problem
    name = host[1:-1] if host.startswith('[') and host.endswith(']') else host
    try:
        ipaddress.ip_address(name)
        return None
    except ValueError:
        pass
    ascii_name = ascii_host(name)
    if name != host or ascii_name is None or not _HOSTNAME.match(ascii_name):
        return 'The host must be a host name or an IP address.'
    return None


def logging_problems(values):
    """What is wrong with the settings of external logging, as {setting name: reason}. Nothing is wrong when the result is empty.

    `values` maps setting names to values. Only settings that are present are checked. The reasons never contain a value.
    """
    problems = {}

    def check(name, problem):
        if problem:
            problems[name] = problem

    protocol = values.get('LOG_AGGREGATOR_PROTOCOL')
    if 'LOG_AGGREGATOR_PROTOCOL' in values and protocol not in PROTOCOLS:
        problems['LOG_AGGREGATOR_PROTOCOL'] = 'The protocol must be https, tcp or udp.'
    host = values.get('LOG_AGGREGATOR_HOST')
    if host:
        if protocol in ('tcp', 'udp'):
            check('LOG_AGGREGATOR_HOST', host_problem(host))
        else:
            problem = _text_problem(host, 'The host')
            if not problem:
                try:
                    name = _split_host(host).hostname
                except ValueError:
                    name = None
                problem = host_problem(name) if name else 'The host must be a host name or an IP address.'
            check('LOG_AGGREGATOR_HOST', problem)
    port = values.get('LOG_AGGREGATOR_PORT')
    if port not in (None, '') and _whole_number(port, 1, 65535) is None:
        problems['LOG_AGGREGATOR_PORT'] = 'The port must be a whole number from 1 to 65535.'
    for name, low, high, label in (
        ('LOG_AGGREGATOR_TCP_TIMEOUT', 0, 3600, 'The timeout must be a whole number of seconds from 0 to 3600.'),
        ('LOG_AGGREGATOR_ACTION_QUEUE_SIZE', 1, 1000000000, 'The queue size must be a whole number from 1 to 1000000000.'),
        ('LOG_AGGREGATOR_ACTION_MAX_DISK_USAGE_GB', 1, 1000000, 'The disk usage must be a whole number of gigabytes from 1 to 1000000.'),
    ):
        if name in values and values[name] is not None and _whole_number(values[name], low, high) is None:
            problems[name] = label
    for name, label in (
        ('LOG_AGGREGATOR_USERNAME', 'The user name'),
        ('LOG_AGGREGATOR_PASSWORD', 'The password'),
        ('LOG_AGGREGATOR_MAX_DISK_USAGE_PATH', 'The folder'),
        ('LOG_AGGREGATOR_RSYSLOGD_ERROR_LOG_FILE', 'The error log file'),
    ):
        if values.get(name) not in (None, ''):
            check(name, _text_problem(values[name], label))
    return problems


def _split_host(host):
    """The host setting of the https protocol may be a bare name, a name with a path, or a URL. Returns the parts of the URL."""
    original = urlparse.urlsplit(host)
    if (not original.scheme and not host.startswith('//')) or original.hostname is None:
        host = 'https://%s' % (host)
    return urlparse.urlsplit(host)


LOGGING_SETTINGS = (
    'LOG_AGGREGATOR_HOST',
    'LOG_AGGREGATOR_PORT',
    'LOG_AGGREGATOR_PROTOCOL',
    'LOG_AGGREGATOR_USERNAME',
    'LOG_AGGREGATOR_PASSWORD',
    'LOG_AGGREGATOR_TCP_TIMEOUT',
    'LOG_AGGREGATOR_ACTION_QUEUE_SIZE',
    'LOG_AGGREGATOR_ACTION_MAX_DISK_USAGE_GB',
    'LOG_AGGREGATOR_MAX_DISK_USAGE_PATH',
    'LOG_AGGREGATOR_RSYSLOGD_ERROR_LOG_FILE',
)


def saved_logging_problems(settings=settings):
    """What is wrong with the saved settings of external logging, as {setting name: reason}. Empty when it is switched off or all is well."""
    if not getattr(settings, 'LOG_AGGREGATOR_ENABLED', False):
        return {}
    return logging_problems({name: getattr(settings, name) for name in LOGGING_SETTINGS if hasattr(settings, name)})


def construct_rsyslog_conf_template(settings=settings):
    tmpl = ''
    parts = []
    enabled = getattr(settings, 'LOG_AGGREGATOR_ENABLED')
    problems = saved_logging_problems(settings)
    if problems:
        # A value saved by an earlier version, or put into the database directly, must not stop rsyslog or change its configuration
        logger.error(
            'External logging is switched off because saved settings are not valid: %s. Correct them under Settings, Logging.',
            ' '.join(f'{name}: {reason}' for name, reason in sorted(problems.items())),
        )
        enabled = False
    host = getattr(settings, 'LOG_AGGREGATOR_HOST', '')
    port = getattr(settings, 'LOG_AGGREGATOR_PORT', '')
    protocol = getattr(settings, 'LOG_AGGREGATOR_PROTOCOL', '')
    timeout = getattr(settings, 'LOG_AGGREGATOR_TCP_TIMEOUT', 5)
    action_queue_size = getattr(settings, 'LOG_AGGREGATOR_ACTION_QUEUE_SIZE', 131072)
    max_disk_space_action_queue = getattr(settings, 'LOG_AGGREGATOR_ACTION_MAX_DISK_USAGE_GB', 1)
    spool_directory = (getattr(settings, 'LOG_AGGREGATOR_MAX_DISK_USAGE_PATH', DEFAULT_SPOOL_DIRECTORY) or DEFAULT_SPOOL_DIRECTORY).rstrip('/') or '/'
    error_log_file = getattr(settings, 'LOG_AGGREGATOR_RSYSLOGD_ERROR_LOG_FILE', '')

    max_bytes = settings.MAX_EVENT_RES_DATA
    if settings.LOG_AGGREGATOR_RSYSLOGD_DEBUG:
        parts.append('$DebugLevel 2')
    parts.extend(
        [
            '$WorkDirectory /var/lib/awx/rsyslog',
            f'$MaxMessageSize {max_bytes}',
            '$IncludeConfig /var/lib/awx/rsyslog/conf.d/*.conf',
            'module(load="imuxsock" SysSock.Use="off")',
            'input(type="imuxsock" Socket="'
            + rsyslog_string(settings.LOGGING['handlers']['external_logger']['address'])
            + '" unlink="on" RateLimit.Burst="0")',
            'template(name="awx" type="string" string="%rawmsg-after-pri%")',
        ]
    )

    if not enabled:
        parts.append('action(type="omfile" file="/dev/null")')  # rsyslog needs *at least* one valid action to start
        tmpl = '\n'.join(parts)
        return tmpl

    # the numbers are checked above; as numbers they can not carry text into the configuration
    port = int(port) if port not in (None, '') else port
    timeout = int(timeout)
    action_queue_size = int(action_queue_size)
    max_disk_space_action_queue = int(max_disk_space_action_queue)

    if not os.path.isabs(spool_directory) or not os.access(spool_directory, os.W_OK):
        spool_directory = DEFAULT_SPOOL_DIRECTORY

    queue_options = [
        f'queue.spoolDirectory="{rsyslog_string(spool_directory)}"',
        'queue.filename="awx-external-logger-action-queue"',
        f'queue.maxDiskSpace="{max_disk_space_action_queue}g"',  # overall disk space for all queue files
        'queue.maxFileSize="100m"',  # individual file size
        'queue.type="LinkedList"',
        'queue.saveOnShutdown="on"',
        'queue.syncqueuefiles="on"',  # (f)sync when checkpoint occurs
        'queue.checkpointInterval="1000"',  # Update disk queue every 1000 messages
        f'queue.size="{action_queue_size}"',  # max number of messages in queue
        f'queue.highwaterMark="{int(action_queue_size * 0.75)}"',  # 75% of queue.size
        f'queue.discardMark="{int(action_queue_size * 0.9)}"',  # 90% of queue.size
        'queue.discardSeverity="5"',  # Only discard notice, info, debug if we must discard anything
    ]

    if protocol.startswith('http'):
        parsed = _split_host(host)

        host = ascii_host(parsed.hostname)
        if ':' in host:
            host = f'[{host}]'  # an IPv6 address in the address of a web server
        host = rsyslog_string(host)
        try:
            if parsed.port:
                port = parsed.port
        except ValueError:
            port = settings.LOG_AGGREGATOR_PORT

        # https://github.com/rsyslog/rsyslog-doc/blob/master/source/configuration/modules/omhttp.rst
        ssl = 'on' if parsed.scheme == 'https' else 'off'
        skip_verify = 'off' if settings.LOG_AGGREGATOR_VERIFY_CERT else 'on'
        allow_unsigned = 'off' if settings.LOG_AGGREGATOR_VERIFY_CERT else 'on'
        if not port:
            port = 443 if parsed.scheme == 'https' else 80

        params = [
            'type="omhttp"',
            f'server="{host}"',
            f'serverport="{port}"',
            f'usehttps="{ssl}"',
            f'allowunsignedcerts="{allow_unsigned}"',
            f'skipverifyhost="{skip_verify}"',
            'action.resumeRetryCount="-1"',
            'template="awx"',
            f'action.resumeInterval="{timeout}"',
        ] + queue_options
        if error_log_file:
            params.append(f'errorfile="{rsyslog_string(error_log_file)}"')
        if parsed.path:
            path = urlparse.quote(parsed.path[1:], safe='/=')
            if parsed.query:
                path = f'{path}?{urlparse.quote(parsed.query)}'
            params.append(f'restpath="{path}"')
        username = rsyslog_string(getattr(settings, 'LOG_AGGREGATOR_USERNAME', ''))
        password = rsyslog_string(getattr(settings, 'LOG_AGGREGATOR_PASSWORD', ''))
        if getattr(settings, 'LOG_AGGREGATOR_TYPE', None) == 'splunk':
            # splunk has a weird authorization header <shrug>
            if password:
                # from omhttp docs:
                # https://www.rsyslog.com/doc/v8-stable/configuration/modules/omhttp.html
                # > Currently only a single additional header/key pair is
                # > configurable, further development is needed to support
                # > arbitrary header key/value lists.
                params.append('httpheaderkey="Authorization"')
                params.append(f'httpheadervalue="Splunk {password}"')
        elif username:
            params.append(f'uid="{username}"')
            if password:
                # you can only have a basic auth password if there's a username
                params.append(f'pwd="{password}"')
        params = ' '.join(params)
        parts.extend(['module(load="omhttp")', f'action({params})'])
    elif protocol and host and port:
        target = ascii_host(host[1:-1] if host.startswith('[') and host.endswith(']') else host)
        params = [
            'type="omfwd"',
            f'target="{rsyslog_string(target)}"',
            f'port="{port}"',
            f'protocol="{rsyslog_string(protocol)}"',
            'action.resumeRetryCount="-1"',
            f'action.resumeInterval="{timeout}"',
            'template="awx"',
        ] + queue_options
        params = ' '.join(params)
        parts.append(f'action({params})')

    else:
        parts.append('action(type="omfile" file="/dev/null")')  # rsyslog needs *at least* one valid action to start
    tmpl = '\n'.join(parts)
    return tmpl


@task(queue='rsyslog_configurer', timeout=600, on_duplicate='queue_one')
def reconfigure_rsyslog():
    tmpl = construct_rsyslog_conf_template()
    # Write config to a temp file then move it to preserve atomicity
    with tempfile.TemporaryDirectory(dir='/var/lib/awx/rsyslog/', prefix='rsyslog-conf-') as temp_dir:
        path = temp_dir + '/rsyslog.conf.temp'
        with open(path, 'w') as f:
            os.chmod(path, 0o640)
            f.write(tmpl + '\n')
        shutil.move(path, '/var/lib/awx/rsyslog/rsyslog.conf')
    supervisor_service_command(command='restart', service='awx-rsyslogd')
