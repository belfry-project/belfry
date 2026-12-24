from unittest import mock

import pytest

from django.conf import settings
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.cache import cache
from django.core.management import call_command

from awx.api.versioning import reverse
from awx.conf.models import Setting
from awx.main.management.commands.update_password import UpdatePassword
from awx.main.models import User

POLICY = {
    'LOCAL_PASSWORD_MIN_LENGTH': 10,
    'LOCAL_PASSWORD_MIN_DIGITS': 2,
    'LOCAL_PASSWORD_MIN_UPPER': 2,
    'LOCAL_PASSWORD_MIN_SPECIAL': 2,
}
GOOD = 'ABcd12!?xyz'
BAD = {
    'short': 'Ab1!Ab1!',
    'LOCAL_PASSWORD_MIN_DIGITS': 'ABcdefgh1!?xyz',
    'LOCAL_PASSWORD_MIN_UPPER': 'Abcdefgh12!?xyz',
    'LOCAL_PASSWORD_MIN_SPECIAL': 'ABcdefgh12!xyz',
}


@pytest.fixture(autouse=True)
def clear_settings_cache():
    def clear():
        cache.clear()
        settings._awx_conf_memoizedcache.clear()

    clear()
    yield
    clear()


@pytest.fixture
def policy_in_db():
    """Store the policy directly in the database, as a migrated AWX database has it."""
    for key, value in POLICY.items():
        Setting.objects.create(key=key, value=value)
    cache.clear()
    settings._awx_conf_memoizedcache.clear()


@pytest.mark.django_db
def test_policy_settings_registered_in_authentication(get, admin):
    response = get(reverse('api:setting_singleton_detail', kwargs={'category_slug': 'authentication'}), admin)
    assert response.status_code == 200
    for key in POLICY:
        assert response.data[key] == 0


@pytest.mark.django_db
def test_policy_settings_in_options(options, admin):
    response = options(reverse('api:setting_singleton_detail', kwargs={'category_slug': 'authentication'}), admin)
    assert response.status_code == 200
    for key in POLICY:
        assert response.data['actions']['PUT'][key]['type'] == 'integer'
        assert response.data['actions']['PUT'][key]['min_value'] == 0
        assert response.data['actions']['PUT'][key]['default'] == 0


@pytest.mark.django_db
def test_policy_from_database_is_read(get, admin, policy_in_db):
    response = get(reverse('api:setting_singleton_detail', kwargs={'category_slug': 'authentication'}), admin)
    for key, value in POLICY.items():
        assert response.data[key] == value


@pytest.mark.django_db
def test_policy_can_be_set_through_api(put, get, admin, post):
    url = reverse('api:setting_singleton_detail', kwargs={'category_slug': 'authentication'})
    assert put(url, {'LOCAL_PASSWORD_MIN_LENGTH': 12}, admin, expect=200).data['LOCAL_PASSWORD_MIN_LENGTH'] == 12
    put(url, {'LOCAL_PASSWORD_MIN_LENGTH': -1}, admin, expect=400)
    post(reverse('api:user_list'), {'username': 'u1', 'password': 'Short1!'}, admin, expect=400)
    post(reverse('api:user_list'), {'username': 'u1', 'password': 'LongEnough1!x'}, admin, expect=201)


@pytest.mark.django_db
@pytest.mark.parametrize('case', list(BAD))
def test_admin_create_user_enforces_policy(post, admin, policy_in_db, case):
    response = post(reverse('api:user_list'), {'username': 'u1', 'password': BAD[case]}, admin, expect=400)
    assert 'password' in response.data
    assert not User.objects.filter(username='u1').exists()


@pytest.mark.django_db
def test_admin_create_user_with_good_password(post, admin, policy_in_db):
    post(reverse('api:user_list'), {'username': 'u1', 'password': GOOD}, admin, expect=201)
    assert User.objects.get(username='u1').check_password(GOOD)


@pytest.mark.django_db
@pytest.mark.parametrize('case', list(BAD))
def test_admin_change_password_enforces_policy(patch, admin, rando, policy_in_db, case):
    patch(reverse('api:user_detail', kwargs={'pk': rando.pk}), {'password': BAD[case]}, admin, expect=400)


@pytest.mark.django_db
def test_admin_change_password_good(patch, admin, rando, policy_in_db):
    patch(reverse('api:user_detail', kwargs={'pk': rando.pk}), {'password': GOOD}, admin, expect=200)
    assert User.objects.get(pk=rando.pk).check_password(GOOD)


@pytest.mark.django_db
@pytest.mark.parametrize('case', list(BAD))
def test_user_changes_own_password_enforces_policy(patch, rando, policy_in_db, case):
    patch(reverse('api:user_detail', kwargs={'pk': rando.pk}), {'password': BAD[case]}, rando, expect=400, middleware=SessionMiddleware(mock.Mock()))


@pytest.mark.django_db
def test_user_changes_own_password_good(patch, rando, policy_in_db):
    patch(reverse('api:user_detail', kwargs={'pk': rando.pk}), {'password': GOOD}, rando, expect=200, middleware=SessionMiddleware(mock.Mock()))
    assert User.objects.get(pk=rando.pk).check_password(GOOD)


@pytest.mark.django_db
def test_no_policy_by_default(post, admin):
    post(reverse('api:user_list'), {'username': 'u1', 'password': 'a'}, admin, expect=201)


@pytest.mark.django_db
def test_update_password_command_ignores_policy_like_awx_24_6_1(rando, policy_in_db):
    """awx-manage update_password sets the password directly, as in AWX 24.6.1."""
    assert UpdatePassword().update_password(rando.username, 'weak')
    assert User.objects.get(pk=rando.pk).check_password('weak')


@pytest.mark.django_db
def test_createsuperuser_command_ignores_policy_like_awx_24_6_1(policy_in_db, monkeypatch):
    """awx-manage createsuperuser (Django's) does not apply the policy either, as in AWX 24.6.1."""
    monkeypatch.setenv('DJANGO_SUPERUSER_PASSWORD', 'weak')
    call_command('createsuperuser', interactive=False, username='root', email='root@example.com')
    user = User.objects.get(username='root')
    assert user.is_superuser and user.check_password('weak')
