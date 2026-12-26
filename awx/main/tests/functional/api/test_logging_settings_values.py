"""The settings API refuses values that could not be written safely into the rsyslog configuration."""

import pytest
from awx.api.versioning import reverse

from awx.main.tests.functional.api.test_settings import _mock_logging_defaults

URL_NAME = 'api:setting_singleton_detail'


def save(put, admin, expect, **values):
    _, data = _mock_logging_defaults()
    data.update(values)
    return put(reverse(URL_NAME, kwargs={'category_slug': 'logging'}), data=data, user=admin, expect=expect)


@pytest.mark.django_db
class TestLoggingValues:
    @pytest.mark.parametrize(
        'field, value',
        [
            ('LOG_AGGREGATOR_USERNAME', 'user\nname'),
            ('LOG_AGGREGATOR_PASSWORD', 'pass\r\nword'),
            ('LOG_AGGREGATOR_MAX_DISK_USAGE_PATH', '/var/lib/awx\naction(type="omprog")'),
            ('LOG_AGGREGATOR_HOST', 'logs.example.org\naction(type="omprog")'),
            ('LOG_AGGREGATOR_HOST', 'logs example org'),
            ('LOG_AGGREGATOR_PORT', 0),
            ('LOG_AGGREGATOR_PORT', 65536),
            ('LOG_AGGREGATOR_TCP_TIMEOUT', -1),
            ('LOG_AGGREGATOR_TCP_TIMEOUT', 100000),
        ],
    )
    def test_refused(self, put, admin, field, value):
        response = save(put, admin, 400, **{field: value})
        assert field in response.data

    def test_tcp_host_must_be_a_name_or_an_address(self, put, admin):
        response = save(put, admin, 400, LOG_AGGREGATOR_PROTOCOL='tcp', LOG_AGGREGATOR_HOST='http://logs.example.org', LOG_AGGREGATOR_PORT=514)
        assert 'LOG_AGGREGATOR_HOST' in response.data

    @pytest.mark.parametrize('host', ['::1', '[::1]', 'fe80::1', '10.0.0.1', 'syslog.example.org'])
    def test_tcp_hosts(self, put, admin, host):
        save(put, admin, 200, LOG_AGGREGATOR_PROTOCOL='tcp', LOG_AGGREGATOR_HOST=host, LOG_AGGREGATOR_PORT=514)

    def test_any_printable_password_is_kept(self, put, admin):
        password = ''.join(chr(c) for c in range(33, 127)) + ' x'  # the field trims spaces at the ends
        save(put, admin, 200, LOG_AGGREGATOR_HOST='logs.example.org', LOG_AGGREGATOR_USERNAME='u', LOG_AGGREGATOR_PASSWORD=password)
        from django.conf import settings

        assert settings.LOG_AGGREGATOR_PASSWORD == password

    def test_connection_test_names_saved_values_that_are_not_valid(self, post, admin, mocker):
        from django.conf import settings

        mocker.patch.object(type(settings), 'LOG_AGGREGATOR_ENABLED', True, create=True)
        mocker.patch('awx.conf.views.saved_logging_problems', return_value={'LOG_AGGREGATOR_PORT': 'The port must be a whole number from 1 to 65535.'})
        response = post(reverse('api:setting_logging_test'), {}, user=admin, expect=400)
        assert 'LOG_AGGREGATOR_PORT' in str(response.data)
