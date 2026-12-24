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
