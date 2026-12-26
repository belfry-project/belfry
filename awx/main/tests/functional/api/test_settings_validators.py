"""All validators registered for a category run, and only for settings that are in the request and differ from the saved value."""

import pytest

from awx.api.versioning import reverse
from awx.conf.models import Setting
from awx.conf.registry import SettingsRegistry
from django.conf import settings as django_settings

URL = reverse('api:setting_singleton_detail', kwargs={'category_slug': 'system'})


@pytest.mark.django_db
def test_allow_list_is_validated_through_the_api(patch, admin):
    patch(URL, user=admin, data={'NOTIFICATION_IP_ALLOW_LIST': ['bad host']}, expect=400)
    patch(URL, user=admin, data={'NOTIFICATION_IP_ALLOW_LIST': ['vm1', 'host_1.example.com']}, expect=200)


@pytest.mark.django_db
def test_csrf_origins_are_validated_through_the_api(patch, admin):
    patch(URL, user=admin, data={'CSRF_TRUSTED_ORIGINS': ['no-scheme.example.com']}, expect=400)
    patch(URL, user=admin, data={'CSRF_TRUSTED_ORIGINS': ['https://ok.example.com']}, expect=200)


@pytest.mark.django_db
@pytest.mark.parametrize('bad', ['CSRF_TRUSTED_ORIGINS', 'NOTIFICATION_IP_ALLOW_LIST'])
def test_every_validator_runs_whichever_setting_is_bad(patch, admin, bad):
    data = {'CSRF_TRUSTED_ORIGINS': ['https://ok.example.com'], 'NOTIFICATION_IP_ALLOW_LIST': ['vm1']}
    data[bad] = ['bad host'] if bad == 'NOTIFICATION_IP_ALLOW_LIST' else ['no-scheme.example.com']
    patch(URL, user=admin, data=data, expect=400)


@pytest.mark.django_db
def test_an_old_saved_value_that_is_not_valid_does_not_block_other_settings(patch, admin):
    Setting.objects.create(key='NOTIFICATION_IP_ALLOW_LIST', value=['bad host'])
    Setting.objects.create(key='CSRF_TRUSTED_ORIGINS', value=['no-scheme.example.com'])
    django_settings._awx_conf_memoizedcache.clear()
    patch(URL, user=admin, data={'ORG_ADMINS_CAN_SEE_ALL_USERS': True}, expect=200)
    # sending the saved value again is not a change either; a new bad value is
    patch(URL, user=admin, data={'NOTIFICATION_IP_ALLOW_LIST': ['bad host']}, expect=200)
    patch(URL, user=admin, data={'NOTIFICATION_IP_ALLOW_LIST': ['another bad one']}, expect=400)


@pytest.fixture
def reg():
    return SettingsRegistry(settings=None)


def test_a_category_with_one_validator_still_gives_that_function(reg):
    def one(serializer, attrs):
        return attrs

    reg.register_validate('cat', one)
    assert reg.get_registered_validate_func('cat') is one


def test_validators_of_a_category_all_run_in_order_and_only_once(reg):
    seen = []

    def first(serializer, attrs):
        seen.append('first')
        return {**attrs, 'a': 1}

    def second(serializer, attrs):
        seen.append(('second', attrs.get('a')))
        return attrs

    reg.register_validate('cat', first)
    reg.register_validate('cat', second)
    reg.register_validate('cat', first)  # registered twice, runs once
    assert reg.get_registered_validate_func('cat')(None, {}) == {'a': 1}
    assert seen == ['first', ('second', 1)]
    reg.unregister_validate('cat')
    assert reg.get_registered_validate_func('cat') is None
