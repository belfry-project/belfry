"""Group and attribute maps: superuser, organization, team and role membership are given and removed on login."""

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import AuthenticatorMap, AuthenticatorUser

from awx.main.tests.functional.external_auth.test_login import failed, ok

pytestmark = pytest.mark.django_db


@pytest.fixture
def maps(authenticator, organization, team, setup_managed_roles):
    AuthenticatorMap.objects.create(
        name='su', authenticator=authenticator, map_type='is_superuser', revoke=True, order=1, triggers={'groups': {'has_or': ['admins']}}
    )
    AuthenticatorMap.objects.create(
        name='orgadmin',
        authenticator=authenticator,
        map_type='role',
        role='Organization Admin',
        organization=organization.name,
        revoke=True,
        order=2,
        triggers={'groups': {'has_or': ['org-admins']}},
    )
    AuthenticatorMap.objects.create(
        name='team',
        authenticator=authenticator,
        map_type='team',
        team=team.name,
        organization=organization.name,
        role='Team Member',
        revoke=True,
        order=3,
        triggers={'groups': {'has_or': ['devs']}},
    )
    return authenticator


def user_of(authenticator):
    return AuthenticatorUser.objects.get(provider=authenticator).user


def test_groups_give_superuser_org_and_team_roles(client, idp, maps, organization, team):
    ok(idp.login(client, maps, groups=['admins', 'org-admins', 'devs']))
    user = user_of(maps)
    assert user.is_superuser
    assert user in organization.admin_role.members.all()
    assert user in team.member_role.members.all()


def test_losing_groups_removes_roles_on_next_login(client, idp, maps, organization, team):
    ok(idp.login(client, maps, groups=['admins', 'org-admins', 'devs']))
    client.logout()
    ok(idp.login(client, maps, groups=['devs']))
    user = user_of(maps)
    user.refresh_from_db()
    assert not user.is_superuser
    assert user not in organization.admin_role.members.all()
    assert user in team.member_role.members.all()
    client.logout()
    ok(idp.login(client, maps, groups=[]))
    assert user not in team.member_role.members.all()


def test_missing_groups_claim_removes_roles_when_revoke(client, idp, maps, organization):
    ok(idp.login(client, maps, groups=['admins']))
    client.logout()
    ok(idp.login(client, maps))  # no groups claim at all
    user = user_of(maps)
    user.refresh_from_db()
    assert not user.is_superuser


def test_group_matching_ignores_case(client, idp, maps):
    ok(idp.login(client, maps, groups=['ADMINS']))
    assert user_of(maps).is_superuser


def test_allow_map_denies_and_removes_new_user(client, idp, authenticator):
    AuthenticatorMap.objects.create(name='allow', authenticator=authenticator, map_type='allow', revoke=True, triggers={'groups': {'has_or': ['staff']}})
    failed(idp.login(client, authenticator, groups=['visitors']), 'access_denied')
    assert not User.objects.exists() and not AuthenticatorUser.objects.exists()
    assert client.get('/api/v2/me/').status_code in (401, 403)
    ok(idp.login(client, authenticator, groups=['staff']))
    assert User.objects.filter(username='alice').exists()


def test_allow_map_denies_existing_user_without_deleting(client, idp, authenticator):
    ok(idp.login(client, authenticator, groups=['staff']))
    AuthenticatorMap.objects.create(name='allow', authenticator=authenticator, map_type='allow', revoke=True, triggers={'groups': {'has_or': ['staff']}})
    client.logout()
    failed(idp.login(client, authenticator, groups=[]))
    assert User.objects.filter(username='alice').exists()


def test_attribute_trigger_uses_id_token_claims(client, idp, authenticator):
    AuthenticatorMap.objects.create(
        name='su',
        authenticator=authenticator,
        map_type='is_superuser',
        revoke=True,
        triggers={'attributes': {'department': {'equals': 'it'}, 'join_condition': 'or'}},
    )
    ok(idp.login(client, authenticator, department='IT'))
    assert user_of(authenticator).is_superuser


def test_created_organization_and_team(client, idp, authenticator, setup_managed_roles):
    from awx.main.models import Organization

    AuthenticatorMap.objects.create(
        name='new', authenticator=authenticator, map_type='organization', organization='Acme', role='Organization Member', triggers={'always': {}}
    )
    ok(idp.login(client, authenticator))
    assert user_of(authenticator) in Organization.objects.get(name='Acme').member_role.members.all()


def test_inactive_user_refused(client, idp, authenticator):
    ok(idp.login(client, authenticator))
    User.objects.update(is_active=False)
    client.logout()
    failed(idp.login(client, authenticator), 'inactive_user')
    assert client.get('/api/v2/me/').status_code in (401, 403)


def test_map_changes_between_providers_do_not_cross(client, idp, make_authenticator, organization, setup_managed_roles):
    one = make_authenticator('awx.external_auth.plugins.oidc', idp, name='one')
    two = make_authenticator('awx.external_auth.plugins.okta', idp, name='two')
    AuthenticatorMap.objects.create(name='su', authenticator=one, map_type='is_superuser', triggers={'always': {}})
    ok(idp.login(client, two))
    assert not user_of(two).is_superuser


def test_system_auditor_role_map(client, idp, authenticator, setup_managed_roles, rando):
    rando.is_system_auditor = True  # creates the 'Platform Auditor' role definition, which the migrations create in a real install
    rando.is_system_auditor = False
    AuthenticatorMap.objects.create(
        name='aud', authenticator=authenticator, map_type='role', role='Platform Auditor', revoke=True, triggers={'groups': {'has_or': ['auditors']}}
    )
    ok(idp.login(client, authenticator, groups=['auditors']))
    assert user_of(authenticator).is_system_auditor
    client.logout()
    ok(idp.login(client, authenticator, groups=[]))
    assert not user_of(authenticator).is_system_auditor


def _allow(authenticator, name, group, revoke, order=0):
    AuthenticatorMap.objects.create(
        name=name, authenticator=authenticator, map_type='allow', revoke=revoke, order=order, triggers={'groups': {'has_or': [group]}}
    )


@pytest.mark.parametrize('groups', [[], ['visitors']])
def test_allow_map_without_revoke_still_refuses(client, idp, authenticator, groups):
    _allow(authenticator, 'allow', 'staff', revoke=False)
    failed(idp.login(client, authenticator, groups=groups), 'access_denied')
    assert not User.objects.exists()
    ok(idp.login(client, authenticator, groups=['staff']))


def test_two_allow_maps_without_revoke_refuse_users_in_neither_group(client, idp, authenticator):
    _allow(authenticator, 'a', 'A', revoke=False, order=0)
    _allow(authenticator, 'b', 'B', revoke=False, order=1)
    failed(idp.login(client, authenticator, groups=['X']), 'access_denied')
    ok(idp.login(client, authenticator, groups=['B']))


def test_existing_user_leaving_the_allowed_group_is_refused_without_revoke(client, idp, authenticator):
    _allow(authenticator, 'allow', 'staff', revoke=False)
    ok(idp.login(client, authenticator, groups=['staff']))
    client.logout()
    failed(idp.login(client, authenticator, groups=['other']))
    assert User.objects.filter(username='alice').exists()


def test_disabled_allow_map_is_ignored(client, idp, authenticator):
    AuthenticatorMap.objects.create(
        name='allow', authenticator=authenticator, map_type='allow', revoke=False, enabled=False, triggers={'groups': {'has_or': ['staff']}}
    )
    ok(idp.login(client, authenticator, groups=['other']))


def test_superuser_map_without_revoke_takes_the_right_away(client, idp, authenticator):
    AuthenticatorMap.objects.create(name='su', authenticator=authenticator, map_type='is_superuser', revoke=False, triggers={'groups': {'has_or': ['admins']}})
    ok(idp.login(client, authenticator, groups=['admins']))
    assert user_of(authenticator).is_superuser
    client.logout()
    ok(idp.login(client, authenticator, groups=[]))
    user = user_of(authenticator)
    user.refresh_from_db()
    assert not user.is_superuser


def test_superuser_flag_is_kept_without_a_superuser_map(client, idp, authenticator):
    ok(idp.login(client, authenticator, groups=[]))
    User.objects.update(is_superuser=True)
    client.logout()
    ok(idp.login(client, authenticator, groups=[]))
    assert User.objects.get(username='alice').is_superuser


def test_only_allow_map_with_unknown_trigger_keys_refuses_everybody(client, idp, authenticator):
    AuthenticatorMap.objects.create(name='broken', authenticator=authenticator, map_type='allow', revoke=True, triggers={'bogus': {}})
    failed(idp.login(client, authenticator, groups=['staff']), 'access_denied')
    assert not User.objects.exists()


def test_invalid_allow_map_next_to_a_matching_one_allows(client, idp, authenticator):
    AuthenticatorMap.objects.create(name='broken', authenticator=authenticator, map_type='allow', revoke=True, order=0, triggers={'bogus': {}})
    _allow(authenticator, 'staff', 'staff', revoke=True, order=1)
    ok(idp.login(client, authenticator, groups=['staff']))
    client.logout()
    failed(idp.login(client, authenticator, groups=['other']), 'access_denied')


def test_invalid_superuser_map_takes_the_flag_away(client, idp, authenticator):
    AuthenticatorMap.objects.create(name='broken', authenticator=authenticator, map_type='is_superuser', revoke=False, triggers={'bogus': {}})
    ok(idp.login(client, authenticator, groups=[]))
    User.objects.update(is_superuser=True)
    client.logout()
    ok(idp.login(client, authenticator, groups=[]))
    assert not User.objects.get(username='alice').is_superuser
