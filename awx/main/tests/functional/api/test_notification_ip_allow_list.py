"""NOTIFICATION_IP_ALLOW_LIST accepts names that are used inside a network."""

import pytest
from rest_framework.exceptions import ValidationError

from awx.main.conf import notification_ip_allow_list_validate


# The validator is called directly: the settings API only runs the last validator registered for a category (a separate matter).
@pytest.mark.parametrize(
    'entry',
    ['vm1', 'host_1.example.com', 'elastic.internal', '.internal.example.com', 'Mail-Relay', 'a1.b2.c3', 'localhost', '10.50.0.0/24', '10.0.0.1', 'fd00::/8'],
)
def test_names_and_addresses_are_accepted(entry):
    attrs = {'NOTIFICATION_IP_ALLOW_LIST': [entry]}
    assert notification_ip_allow_list_validate(None, attrs) == attrs


@pytest.mark.parametrize(
    'entry', ['bad host', 'http://vm1', 'vm1/path', '-vm1', 'vm1-', 'a..b', '999.1.1.1', '1.2.3', '', 'vm1:8080', 'x' * 64 + '.example.com']
)
def test_things_that_are_no_host_name_are_refused(entry):
    with pytest.raises(ValidationError):
        notification_ip_allow_list_validate(None, {'NOTIFICATION_IP_ALLOW_LIST': [entry]})
