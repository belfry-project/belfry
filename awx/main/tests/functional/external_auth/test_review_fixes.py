"""Fixes after the security review: no local passwords for external users, fail closed on roles, Entra guests, audit, issuer."""

import json
import logging
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import Authenticator, AuthenticatorMap, AuthenticatorUser

from awx.main.models import ActivityStream
from awx.main.tests.functional.external_auth.conftest import ENTRA, OIDC, TENANT
from awx.main.tests.functional.external_auth.fake_idp import FakeIdP
from awx.main.tests.functional.external_auth.test_login import failed, logged_in, ok

pytestmark = pytest.mark.django_db


def patch(client, url, data):
    return client.patch(url, json.dumps(data), content_type='application/json')


def post(client, url, data):
    return client.post(url, json.dumps(data), content_type='application/json')


class TestNoPasswordForExternalUsers:
    def sso_user(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        return AuthenticatorUser.objects.get().user

    def test_user_cannot_set_own_password(self, client, idp, authenticator):
        user = self.sso_user(client, idp, authenticator)
        resp = patch(client, f'/api/v2/users/{user.pk}/', {'password': 'Aa1!local-password-xyz'})
        assert resp.status_code == 400
        assert 'external login method' in json.dumps(resp.json()['password'])
        user.refresh_from_db()
        assert not user.has_usable_password()

    def test_admin_cannot_set_password_either(self, client, idp, authenticator, admin):
        user = self.sso_user(client, idp, authenticator)
        other = type(client)()
        other.force_login(admin)
        assert patch(other, f'/api/v2/users/{user.pk}/', {'password': 'Aa1!local-password-xyz'}).status_code == 400
        assert not User.objects.get(pk=user.pk).has_usable_password()

    def test_placeholder_and_other_edits_still_work(self, client, idp, authenticator):
        user = self.sso_user(client, idp, authenticator)
        resp = patch(client, f'/api/v2/users/{user.pk}/', {'password': '$encrypted$', 'first_name': 'Changed'})
        assert resp.status_code == 200, resp.content
        user.refresh_from_db()
        assert user.first_name == 'Changed' and not user.has_usable_password()

    def test_after_removing_the_link_the_password_can_be_set(self, client, idp, authenticator, admin):
        user = self.sso_user(client, idp, authenticator)
        AuthenticatorUser.objects.all().delete()
        client.force_login(admin)
        assert patch(client, f'/api/v2/users/{user.pk}/', {'password': 'Aa1!local-password-xyz'}).status_code == 200
        assert User.objects.get(pk=user.pk).has_usable_password()

    def test_local_user_unaffected(self, client, admin, rando):
        client.force_login(admin)
        assert patch(client, f'/api/v2/users/{rando.pk}/', {'password': 'Aa1!local-password-xyz'}).status_code == 200

    def test_external_account_field(self, client, idp, authenticator, admin, rando):
        user = self.sso_user(client, idp, authenticator)
        assert client.get(f'/api/v2/users/{user.pk}/').json()['external_account'] == 'oidc'
        client.force_login(admin)
        assert client.get(f'/api/v2/users/{rando.pk}/').json()['external_account'] is None


class TestUserListQueries:
    def count_queries(self, client):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            assert client.get('/api/v2/users/').status_code == 200
        return len([q for q in ctx.captured_queries if 'dab_authentication_authenticatoruser' in q['sql']])

    def test_external_account_does_not_add_a_query_per_user(self, client, admin, authenticator):
        client.force_login(admin)

        def add_users(n, offset):
            for i in range(n):
                user = User.objects.create(username=f'u{offset + i}')
                AuthenticatorUser.objects.create(user=user, uid=f'uid{offset + i}', provider=authenticator)

        add_users(2, 0)
        few = self.count_queries(client)
        add_users(8, 2)
        many = self.count_queries(client)
        assert few == many == 1
        results = client.get('/api/v2/users/').json()['results']
        assert {r['external_account'] for r in results if r['username'].startswith('u')} == {'oidc'}
        assert [r['external_account'] for r in results if r['username'] == 'admin'] == [None]


class TestFailClosedOnRoles:
    @pytest.fixture
    def maps(self, authenticator, organization, setup_managed_roles):
        AuthenticatorMap.objects.create(
            name='org-admins',
            authenticator=authenticator,
            map_type='organization',
            organization=organization.name,
            role='Organization Admin',
            revoke=True,
            triggers={'groups': {'has_or': ['org-admins']}},
        )
        return authenticator

    BREAK = 'ansible_base.authentication.utils.claims.ReconcileUser.manage_permissions'

    def test_existing_user_login_is_refused_and_not_logged_in(self, client, idp, maps, organization):
        ok(idp.login(client, maps, groups=['org-admins']))
        user = AuthenticatorUser.objects.get().user
        assert user in organization.admin_role.members.all()
        client.logout()
        with mock.patch(self.BREAK, side_effect=RuntimeError('database trouble')):
            failed(idp.login(client, maps, groups=[]), 'roles_failed')
        assert not logged_in(client)

    def test_new_user_is_not_left_behind(self, client, idp, maps):
        with mock.patch(self.BREAK, side_effect=RuntimeError('database trouble')):
            failed(idp.login(client, maps, groups=['org-admins']), 'roles_failed')
        assert not User.objects.exists() and not AuthenticatorUser.objects.exists()
        assert not logged_in(client)

    def test_partial_work_is_rolled_back(self, client, idp, maps, organization):
        ok(idp.login(client, maps, groups=['org-admins']))
        user = AuthenticatorUser.objects.get().user
        client.logout()

        def half_done(self_):
            organization.admin_role.members.remove(user)  # removal done, then the failure
            raise RuntimeError('boom')

        with mock.patch(self.BREAK, half_done):
            failed(idp.login(client, maps, groups=[]), 'roles_failed')
        assert user in organization.admin_role.members.all()


class TestEntraGuests:
    @pytest.fixture
    def entra(self, make_authenticator, entra_idp):
        return make_authenticator(ENTRA, entra_idp, LINK_EXISTING_USERS=True)

    @pytest.fixture
    def local(self, db):
        user = User(username='alice', email='alice@contoso.com')
        user.set_unusable_password()
        user.save()
        return user

    def claims(self, **kw):
        base = dict(tid=TENANT, oid='oid-1', ver='2.0', preferred_username='a.smith@contoso.com', email='alice@contoso.com', sub='pairwise')
        base.update(kw)
        return base

    def test_member_links_by_email(self, client, entra_idp, entra, local):
        ok(entra_idp.login(client, entra, **self.claims()))
        assert AuthenticatorUser.objects.get().user.pk == local.pk

    def test_member_with_idp_of_own_tenant_links(self, client, entra_idp, entra, local):
        ok(entra_idp.login(client, entra, **self.claims(idp=f'https://sts.windows.net/{TENANT}/', acct=0)))
        assert AuthenticatorUser.objects.get().user.pk == local.pk

    @pytest.mark.parametrize(
        'guest',
        [
            {'preferred_username': 'alice_partner.com#EXT#@contoso.onmicrosoft.com'},
            {'idp': 'https://sts.windows.net/99999999-2222-3333-4444-555555555555/'},
            {'idp': 'live.com'},
            {'acct': 1},
        ],
    )
    def test_guest_never_links(self, client, entra_idp, entra, local, guest):
        ok(entra_idp.login(client, entra, **self.claims(**guest)))
        assert AuthenticatorUser.objects.get().user.pk != local.pk

    def test_guest_with_local_username_never_links(self, client, entra_idp, entra, local):
        ok(entra_idp.login(client, entra, **self.claims(preferred_username='alice', acct=1)))
        assert AuthenticatorUser.objects.get().user.pk != local.pk


class TestAudit:
    def entries(self, object1):
        return list(ActivityStream.objects.filter(object1=object1).order_by('pk'))

    def test_authenticator_create_update_delete_without_secrets(self, client, admin):
        client.force_login(admin)
        body = {
            'name': 'corp',
            'type': OIDC,
            'enabled': True,
            'configuration': {'ISSUER': 'https://idp.example.com', 'KEY': 'client', 'SECRET': 'topsecret-one'},
        }
        pk = post(client, '/api/v2/authenticators/', body).json()['id']
        cfg = client.get(f'/api/v2/authenticators/{pk}/').json()['configuration']
        assert patch(client, f'/api/v2/authenticators/{pk}/', {'enabled': False, 'configuration': cfg}).status_code == 200
        cfg['SECRET'] = 'topsecret-two'
        assert patch(client, f'/api/v2/authenticators/{pk}/', {'configuration': cfg}).status_code == 200
        assert client.delete(f'/api/v2/authenticators/{pk}/').status_code == 204

        created, disabled, secret_changed, deleted = self.entries('authenticator')
        assert [e.operation for e in (created, disabled, secret_changed, deleted)] == ['create', 'update', 'update', 'delete']
        assert created.actor == admin
        assert json.loads(disabled.changes) == {'enabled': [True, False]}
        assert json.loads(secret_changed.changes) == {'configuration': {'SECRET': ['$encrypted$', '$encrypted$']}}
        everything = ' '.join(e.changes for e in self.entries('authenticator'))
        assert 'topsecret' not in everything
        assert json.loads(created.changes)['configuration']['SECRET'] == '$encrypted$'

    def test_maps_are_audited(self, client, admin, authenticator):
        client.force_login(admin)
        body = {
            'name': 'admins',
            'authenticator': authenticator.pk,
            'map_type': 'is_superuser',
            'revoke': True,
            'order': 1,
            'triggers': {'groups': {'has_or': ['a']}},
        }
        pk = post(client, '/api/v2/authenticator_maps/', body).json()['id']
        assert patch(client, f'/api/v2/authenticator_maps/{pk}/', {'triggers': {'groups': {'has_or': ['b']}}}).status_code == 200
        assert client.delete(f'/api/v2/authenticator_maps/{pk}/').status_code == 204
        assert [e.operation for e in self.entries('authenticator_map')] == ['create', 'update', 'delete']

    def test_entries_visible_in_activity_stream_api_for_admin(self, client, admin, authenticator):
        client.force_login(admin)
        results = client.get('/api/v2/activity_stream/?object1=authenticator').json()['results']
        assert results and results[0]['operation'] == 'create'

    def test_linking_an_existing_user_is_logged_and_in_activity_stream(self, client, idp, make_authenticator, caplog):
        linking = make_authenticator(OIDC, idp, LINK_EXISTING_USERS=True)
        existing = User(username='alice', email='alice@example.com')
        existing.set_unusable_password()
        existing.save()
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.audit'):
            ok(idp.login(client, linking))
        assert 'linked to EXISTING user alice' in caplog.text
        entry = ActivityStream.objects.get(object1='user', object_relationship_type='external login linked to an existing user')
        assert existing in entry.user.all()
        assert json.loads(entry.changes)['external_login_linked']['slug'] == linking.slug

    def test_new_user_is_not_reported_as_linking(self, client, idp, authenticator, caplog):
        ok(idp.login(client, authenticator))
        assert 'EXISTING' not in caplog.text
        assert not ActivityStream.objects.filter(object_relationship_type='external login linked to an existing user').exists()


class TestIssuerAsEntered:
    def test_issuer_with_trailing_slash_works_and_is_stored_as_entered(self, client, admin):
        provider = FakeIdP(issuer='https://idp.example.com/')
        with provider.installed():
            client.force_login(admin)
            body = {
                'name': 'slash',
                'type': OIDC,
                'enabled': True,
                'configuration': {'ISSUER': 'https://idp.example.com/', 'KEY': 'belfry-client', 'SECRET': 's3cret'},
            }
            resp = post(client, '/api/v2/authenticators/', body)
            assert resp.status_code == 201, resp.content
            assert resp.json()['configuration']['ISSUER'] == 'https://idp.example.com/'
            client.logout()
            ok(provider.login(client, Authenticator.objects.get(), sub='slash-user'))
            assert any(url == 'https://idp.example.com/.well-known/openid-configuration' for _m, url in provider.calls)

    def test_issuer_without_slash_still_works(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))


class TestMissingGroupsClaim:
    @pytest.fixture
    def with_group_map(self, authenticator):
        AuthenticatorMap.objects.create(name='a', authenticator=authenticator, map_type='is_superuser', triggers={'groups': {'has_or': ['x']}})
        return authenticator

    def test_warns_and_names_the_claim(self, client, idp, with_group_map, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.pipeline'):
            ok(idp.login(client, with_group_map))
        assert 'no "groups" claim' in caplog.text

    def test_no_warning_when_claim_is_present(self, client, idp, with_group_map, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.pipeline'):
            ok(idp.login(client, with_group_map, groups=[]))
        assert 'claim at all' not in caplog.text

    def test_no_warning_without_group_maps(self, client, idp, authenticator, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.pipeline'):
            ok(idp.login(client, authenticator))
        assert 'claim at all' not in caplog.text


class TestDisableLocalAuthDoesNotDependOnTheSettingsRegistry:
    def test_value_in_the_registry_does_not_matter(self, client, admin):
        """A previous test (any order) may have left DISABLE_LOCAL_AUTH set to something in the registry: the helper overrides it."""
        from django.conf import settings as django_settings

        from awx.main.tests.functional.external_auth.support import _SettingsProxy

        proxy = _SettingsProxy()
        try:
            django_settings.DISABLE_LOCAL_AUTH = False
            proxy.DISABLE_LOCAL_AUTH = True
            import awx.main.middleware

            assert awx.main.middleware.settings.DISABLE_LOCAL_AUTH is True
        finally:
            proxy.restore()
        assert awx.main.middleware.settings.DISABLE_LOCAL_AUTH is False


class TestLoginDataCannotBeQueried:
    """A normal user must not guess the provider ids of others or see who uses which login method through list filters."""

    @pytest.fixture
    def linked(self, client, idp, authenticator):
        ok(idp.login(client, authenticator, sub='secret-uid-123'))
        client.logout()
        return AuthenticatorUser.objects.get()

    PATHS = [
        'authenticator_users__uid=secret-uid-123',
        'authenticator_users__uid__startswith=sec',
        'authenticator_users__uid__icontains=cret',
        'authenticator_users__provider=1',
        'authenticator_users__provider__name=x',
        'authenticator_users__provider__slug__startswith=s',
        'authenticator_users__isnull=false',
        'authenticator_users__user=1',
        'or__authenticator_users__uid=x',
        'not__authenticator_users__uid=x',
        'chain__authenticator_users__uid=x',
        'authenticator_users__uid__search=x',
        'social_auth__uid=x',
        'order_by=authenticator_users__uid',
        'order_by=-authenticator_users__provider__name',
        'order_by=username,authenticator_users__uid',
    ]

    @pytest.mark.parametrize('query', PATHS)
    def test_normal_user_refused_on_users(self, client, rando, linked, query):
        client.force_login(rando)
        resp = client.get(f'/api/v2/users/?{query}')
        assert resp.status_code == 403, resp.content
        assert 'secret-uid' not in resp.content.decode()

    @pytest.mark.parametrize(
        'url',
        [
            '/api/v2/users/?activity_stream__actor__authenticator_users__uid=x',
            '/api/v2/teams/?created_by__authenticator_users__uid=x',
            '/api/v2/teams/?modified_by__authenticator_users__provider=1',
            '/api/v2/organizations/?created_by__authenticator_users__uid__startswith=s',
            '/api/v2/organizations/?created_by__social_auth__uid=x',
            '/api/v2/teams/?order_by=created_by__authenticator_users__uid',
            '/api/v2/credentials/?created_by__authenticator_users__uid=x',
            '/api/v2/projects/?created_by__authenticator_users__provider__name=x',
        ],
    )
    def test_normal_user_refused_through_other_relations(self, client, rando, linked, url):
        client.force_login(rando)
        assert client.get(url).status_code == 403

    def test_sub_lists_and_access_lists_refused(self, client, rando, linked, organization, team):
        organization.member_role.members.add(rando)
        client.force_login(rando)
        for url in (
            f'/api/v2/organizations/{organization.pk}/users/?authenticator_users__uid=x',
            f'/api/v2/teams/{team.pk}/users/?authenticator_users__uid=x',
            f'/api/v2/organizations/{organization.pk}/access_list/?authenticator_users__uid=x',
            f'/api/v2/users/{rando.pk}/teams/?created_by__authenticator_users__uid=x',
        ):
            assert client.get(url).status_code == 403, url

    def test_superuser_may_filter_and_count_linked_users(self, client, admin, linked, authenticator):
        client.force_login(admin)
        resp = client.get(f'/api/v2/users/?authenticator_users__provider__id={authenticator.pk}')
        assert resp.status_code == 200 and resp.json()['count'] == 1
        assert client.get('/api/v2/users/?authenticator_users__uid__startswith=secret').json()['count'] == 1
        assert client.get('/api/v2/users/?order_by=authenticator_users__uid').status_code == 200

    def test_normal_filters_still_work(self, client, rando, linked):
        client.force_login(rando)
        assert client.get('/api/v2/users/?username=nobody').status_code == 200
        assert client.get('/api/v2/users/?username__startswith=r&order_by=-username').status_code == 200
        assert client.get('/api/v2/teams/?created_by__username=x&order_by=name').status_code == 200
        assert client.get('/api/v2/users/?search=rando').status_code == 200

    def test_without_the_guard_the_leak_exists(self, client, rando, linked, settings):
        """Documents what the guard prevents: the library filter alone matches on the provider id."""
        from awx.external_auth import filters

        assert filters.goes_through_restricted_model(User, 'authenticator_users__uid')
        assert not filters.goes_through_restricted_model(User, 'username__startswith')
        assert not filters.goes_through_restricted_model(User, 'teams__name')
