"""A groups claim that is one string counts as a list with one group."""

import pytest

from ansible_base.authentication.models import AuthenticatorMap

from awx.main.tests.functional.external_auth.test_login import ok
from awx.main.tests.functional.external_auth.test_maps import user_of

pytestmark = pytest.mark.django_db


class TestGroupsClaimAsOneString:
    @pytest.fixture
    def team_map(self, authenticator, organization, team, setup_managed_roles):
        AuthenticatorMap.objects.create(
            name='team',
            authenticator=authenticator,
            map_type='team',
            team=team.name,
            organization=organization.name,
            role='Team Member',
            revoke=True,
            order=1,
            triggers={'groups': {'has_or': ['devs']}},
        )
        return authenticator

    @pytest.mark.parametrize('groups', [['devs'], 'devs'])
    def test_one_group_as_list_or_string(self, client, idp, team_map, team, groups):
        ok(idp.login(client, team_map, groups=groups))
        assert user_of(team_map) in team.member_role.members.all()

    def test_string_is_not_split(self, client, idp, team_map, team):
        ok(idp.login(client, team_map, groups='devs,ops'))
        assert user_of(team_map) not in team.member_role.members.all()

    def test_string_group_still_removes_roles_that_no_longer_apply(self, client, idp, team_map, team):
        ok(idp.login(client, team_map, groups='devs'))
        client.logout()
        ok(idp.login(client, team_map, groups='other'))
        assert user_of(team_map) not in team.member_role.members.all()

    @pytest.mark.parametrize('groups', ['', '   ', '\n'])
    def test_blank_string_is_no_group_not_a_group_with_an_empty_name(self, authenticator, groups):
        from awx.external_auth.plugins.oidc import AuthenticatorPlugin

        plugin = AuthenticatorPlugin(database_instance=authenticator)
        assert plugin._groups_as_list({'groups': groups}) == {'groups': []}
        assert plugin._groups_as_list({'groups': 'devs'}) == {'groups': ['devs']}
        assert plugin._groups_as_list({'groups': ['devs', '']}) == {'groups': ['devs', '']}  # a list is left as it is

    def test_blank_string_removes_roles_that_no_longer_apply(self, client, idp, team_map, team):
        ok(idp.login(client, team_map, groups='devs'))
        client.logout()
        ok(idp.login(client, team_map, groups=''))
        assert user_of(team_map) not in team.member_role.members.all()
