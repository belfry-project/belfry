"""NOTIFICATION_SEND_TIMEOUT has an upper limit for what is entered; a larger value saved earlier still works."""

import pytest
from django.conf import settings as django_settings

from awx.api.versioning import reverse
from awx.conf.models import Setting
from awx.main.notifications.base import send_timeout

URL = reverse('api:setting_singleton_detail', kwargs={'category_slug': 'system'})


@pytest.mark.django_db
@pytest.mark.parametrize('value, status', [(1, 200), (3600, 200), (3601, 400), (86400, 400), (0, 400)])
def test_send_timeout_has_an_upper_limit(patch, admin, value, status):
    patch(URL, user=admin, data={'NOTIFICATION_SEND_TIMEOUT': value}, expect=status)


@pytest.mark.django_db
def test_a_larger_value_that_was_saved_before_still_works(get, patch, admin):
    Setting.objects.create(key='NOTIFICATION_SEND_TIMEOUT', value=7200)
    django_settings._awx_conf_memoizedcache.clear()
    assert django_settings.NOTIFICATION_SEND_TIMEOUT == 7200
    assert send_timeout() == 7200
    assert get(URL, user=admin, expect=200).data['NOTIFICATION_SEND_TIMEOUT'] == 7200
    # saving another system setting does not trip over it
    patch(URL, user=admin, data={'ORG_ADMINS_CAN_SEE_ALL_USERS': True}, expect=200)
    assert django_settings.NOTIFICATION_SEND_TIMEOUT == 7200
