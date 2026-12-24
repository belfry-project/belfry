"""The rules shared with OIDC, for SAML: linking, guests, groups and maps, overage, passwords, audit, roles, local login."""

import json
import logging
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import Authenticator, AuthenticatorMap, AuthenticatorUser

from awx.main.models import ActivityStream
from awx.main.tests.functional.external_auth import saml_support as s
from awx.main.tests.functional.external_auth.fake_saml_idp import FakeSamlIdP
from awx.main.tests.functional.external_auth.test_login import failed, logged_in, ok

pytestmark = pytest.mark.django_db

BREAK = 'ansible_base.authentication.utils.claims.ReconcileUser.manage_permissions'


def do_login(auth, idp, browser=None, **kw):
    browser = browser or s.new_browser()
    response, request, tree = s.login(browser, auth, idp, **kw)
    return browser, response


def user_of(auth):
    return AuthenticatorUser.objects.get(provider=auth).user


class TestFirstLogin:
    def test_creates_user_with_session_and_details(self, saml, saml_idp):
        browser, response = do_login(saml, saml_idp)
        ok(response)
        user = user_of(saml)
        assert (user.username, user.email, user.first_name, user.last_name) == ('alice', 'alice@example.com', 'Alice', 'Example')
        assert not user.has_usable_password()
        assert browser.get('/api/v2/me/').status_code == 200
        assert response.cookies['userLoggedIn'].value == 'true'
        assert response['X-API-Session-Cookie-Name']
        assert AuthenticatorUser.objects.get().uid == 'user-1'

    def test_stored_identity_has_no_assertion_or_name_id(self, saml, saml_idp):
        ok(do_login(saml, saml_idp)[1])
        extra = AuthenticatorUser.objects.get().extra_data
        extra.pop('auth_time')
        assert extra == {'iss': saml_idp.entity_id, 'name_id_format': 'urn:oasis:names:tc:SAML:2.0:nameid-format:persistent'}

    def test_second_login_is_the_same_user_even_if_attributes_change(self, saml, saml_idp):
        ok(do_login(saml, saml_idp)[1])
        ok(do_login(saml, saml_idp, attributes={'username': ['renamed'], 'email': ['new@example.com'], 'firstName': ['A'], 'lastName': ['B']})[1])
        user = user_of(saml)
        assert User.objects.count() == 1 and user.username == 'alice' and user.email == 'new@example.com' and user.first_name == 'A'

    def test_different_user_id_is_a_different_user(self, saml, saml_idp):
        ok(do_login(saml, saml_idp)[1])
        ok(do_login(saml, saml_idp, name_id='user-2')[1])
        assert User.objects.count() == 2

    def test_username_taken_by_a_local_user_gets_a_suffix(self, saml, saml_idp, rando):
        rando.username = 'alice'
        rando.save()
        ok(do_login(saml, saml_idp)[1])
        assert user_of(saml).username.startswith('alice-') and user_of(saml).pk != rando.pk

    def test_email_of_a_local_superuser_does_not_link(self, saml, saml_idp, admin):
        ok(do_login(saml, saml_idp, attributes={'username': ['someone'], 'email': [admin.email]})[1])
        assert user_of(saml).pk != admin.pk
        admin.refresh_from_db()
        assert admin.is_superuser and not admin.has_usable_password() is None

    def test_without_username_and_names_the_email_is_used_for_the_name(self, saml, saml_idp):
        ok(do_login(saml, saml_idp, attributes={'email': ['bob.smith@example.com']})[1])
        assert user_of(saml).username == 'bob.smith'

    def test_disabled_authenticator(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(enabled=False)
        browser = s.new_browser()
        assert browser.get(f'/api/social/login/{auth.slug}/').status_code == 404

    def test_authenticator_disabled_after_start(self, saml, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        Authenticator.objects.filter(pk=saml.pk).update(enabled=False)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        failed(s.post_response(browser, request, saml_idp, tree), 'authenticator_disabled')

    def test_unknown_slug(self, saml_idp, sp_settings, db):
        assert s.new_browser().get('/api/social/login/nothing/').status_code == 404

    def test_inactive_user_is_refused(self, saml, saml_idp):
        ok(do_login(saml, saml_idp)[1])
        User.objects.update(is_active=False)
        failed(do_login(saml, saml_idp)[1])

    def test_issuer_change_blocks_existing_links(self, saml, saml_idp, make_saml_authenticator):
        ok(do_login(saml, saml_idp)[1])
        configuration = dict(saml.configuration, IDP_ENTITY_ID='https://other-idp.example.com/')
        Authenticator.objects.filter(pk=saml.pk).update(configuration=configuration)
        other = FakeSamlIdP(entity_id='https://other-idp.example.com/')
        saml.refresh_from_db()
        saml.configuration['IDP_CERT'] = other.cert
        saml.save()
        failed(do_login(saml, other)[1], 'identity_changed')


class TestOptInLinking:
    @pytest.fixture
    def linking(self, make_saml_authenticator):
        return make_saml_authenticator(LINK_EXISTING_USERS=True)

    @pytest.fixture
    def migrated(self, db):
        user = User(username='alice', email='alice@example.com')
        user.set_unusable_password()
        user.save()
        return user

    def test_links_by_username(self, saml_idp, linking, migrated):
        ok(do_login(linking, saml_idp, attributes={'username': ['alice'], 'email': ['other@example.com']})[1])
        assert user_of(linking).pk == migrated.pk and User.objects.count() == 1

    def test_default_off(self, saml, saml_idp, migrated):
        ok(do_login(saml, saml_idp)[1])
        assert user_of(saml).pk != migrated.pk

    def test_email_alone_does_not_link_unless_the_identity_provider_guarantees_it(self, linking, saml_idp, migrated):
        ok(do_login(linking, saml_idp, attributes={'username': ['someone-else'], 'email': ['alice@example.com']})[1])
        assert user_of(linking).pk != migrated.pk

    def test_verified_email_links_when_the_identity_provider_guarantees_it(self, make_saml_authenticator, saml_idp, migrated):
        auth = make_saml_authenticator(LINK_EXISTING_USERS=True, EMAIL_VERIFIED_BY_IDP=True)
        ok(do_login(auth, saml_idp, attributes={'username': ['someone-else'], 'email': ['alice@example.com']})[1])
        assert user_of(auth).pk == migrated.pk

    @pytest.mark.parametrize('change', ['password', 'superuser', 'auditor', 'linked', 'inactive'])
    def test_conditions(self, saml_idp, linking, migrated, make_saml_authenticator, change):
        if change == 'password':
            migrated.set_password('secret-pw')
        elif change == 'superuser':
            migrated.is_superuser = True
        elif change == 'inactive':
            migrated.is_active = False
        migrated.save()
        if change == 'auditor':
            migrated.is_system_auditor = True
        if change == 'linked':
            AuthenticatorUser.objects.create(user=migrated, uid='x', provider=make_saml_authenticator(name='other'))
        ok(do_login(linking, saml_idp)[1])
        assert AuthenticatorUser.objects.get(provider=linking).user.pk != migrated.pk
        migrated.refresh_from_db()
        assert migrated.is_superuser == (change == 'superuser')

    def test_linking_is_audited(self, linking, saml_idp, migrated, caplog):
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.audit'):
            ok(do_login(linking, saml_idp)[1])
        assert 'linked to EXISTING user alice' in caplog.text
        entry = ActivityStream.objects.get(object1='user', object_relationship_type='external login linked to an existing user')
        assert migrated in entry.user.all()


class TestEntraSaml:
    TENANT = '11111111-2222-3333-4444-555555555555'
    CLAIM = 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/'
    MS = 'http://schemas.microsoft.com/'

    @pytest.fixture
    def entra_idp(self):
        return FakeSamlIdP(entity_id=f'https://sts.windows.net/{self.TENANT}/', sso_url=f'https://login.microsoftonline.com/{self.TENANT}/saml2')

    @pytest.fixture
    def entra(self, make_saml_authenticator, entra_idp):
        auth = make_saml_authenticator(idp=entra_idp, PRESET='entra_id', LINK_EXISTING_USERS=True, EMAIL_VERIFIED_BY_IDP=True)
        for name in ('GROUPS_CLAIM', 'ATTR_USERNAME', 'ATTR_EMAIL', 'ATTR_FIRST_NAME', 'ATTR_LAST_NAME'):
            auth.configuration.pop(name)
        auth.configuration.update(
            GROUPS_CLAIM=f'{self.MS}ws/2008/06/identity/claims/groups',
            ATTR_USERNAME=f'{self.CLAIM}name',
            ATTR_EMAIL=f'{self.CLAIM}emailaddress',
            ATTR_FIRST_NAME=f'{self.CLAIM}givenname',
            ATTR_LAST_NAME=f'{self.CLAIM}surname',
            UID_ATTRIBUTE=f'{self.MS}identity/claims/objectidentifier',
        )
        auth.save()
        return auth

    def attributes(self, **kw):
        base = {
            f'{self.CLAIM}name': ['a.smith@contoso.com'],
            f'{self.CLAIM}emailaddress': ['a.smith@contoso.com'],
            f'{self.CLAIM}givenname': ['Alex'],
            f'{self.CLAIM}surname': ['Smith'],
            f'{self.MS}identity/claims/objectidentifier': ['oid-1'],
            f'{self.MS}identity/claims/tenantid': [self.TENANT],
            f'{self.MS}identity/claims/identityprovider': [f'https://sts.windows.net/{self.TENANT}/'],
            f'{self.MS}ws/2008/06/identity/claims/groups': ['11111111-aaaa-bbbb-cccc-000000000001'],
        }
        base.update(kw)
        return base

    def login(self, entra, entra_idp, **kw):
        # the default Entra name id is the UPN with format emailAddress: it is not used, the object id is
        return do_login(entra, entra_idp, name_id='a.smith@contoso.com', name_id_format='urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress', **kw)

    def test_login_uses_object_id_and_claim_uris(self, entra, entra_idp):
        ok(self.login(entra, entra_idp, attributes=self.attributes())[1])
        user = user_of(entra)
        assert AuthenticatorUser.objects.get().uid == 'oid-1'
        assert (user.username, user.first_name, user.last_name, user.email) == ('a.smith@contoso.com', 'Alex', 'Smith', 'a.smith@contoso.com')

    def test_renaming_the_user_keeps_the_account(self, entra, entra_idp):
        ok(self.login(entra, entra_idp, attributes=self.attributes())[1])
        ok(
            self.login(
                entra,
                entra_idp,
                attributes=self.attributes(**{f'{self.CLAIM}name': ['a.jones@contoso.com'], f'{self.CLAIM}emailaddress': ['a.jones@contoso.com']}),
            )[1]
        )
        assert User.objects.count() == 1 and AuthenticatorUser.objects.count() == 1

    @pytest.mark.parametrize('link', ['groups.link', 'http://schemas.microsoft.com/claims/groups.link'])
    def test_groups_overage_refuses_the_login(self, entra, entra_idp, link):
        attrs = self.attributes()
        del attrs[f'{self.MS}ws/2008/06/identity/claims/groups']
        attrs[link] = ['https://graph.windows.net/x/users/y/getMemberObjects']
        failed(self.login(entra, entra_idp, attributes=attrs)[1], 'groups_overage')
        assert not User.objects.exists()

    def test_overage_does_not_strip_the_roles_of_an_existing_user(self, entra, entra_idp, organization, setup_managed_roles):
        AuthenticatorMap.objects.create(
            name='orgadmin',
            authenticator=entra,
            map_type='organization',
            organization=organization.name,
            role='Organization Admin',
            revoke=True,
            triggers={'groups': {'has_or': ['11111111-aaaa-bbbb-cccc-000000000001']}},
        )
        ok(self.login(entra, entra_idp, attributes=self.attributes())[1])
        user = user_of(entra)
        assert user in organization.admin_role.members.all()
        attrs = self.attributes()
        del attrs[f'{self.MS}ws/2008/06/identity/claims/groups']
        attrs['http://schemas.microsoft.com/claims/groups.link'] = ['https://graph/...']
        failed(self.login(entra, entra_idp, attributes=attrs)[1], 'groups_overage')
        assert user in organization.admin_role.members.all()

    @pytest.fixture
    def local(self, db):
        user = User(username='a.smith@contoso.com', email='a.smith@contoso.com')
        user.set_unusable_password()
        user.save()
        return user

    def test_member_links(self, entra, entra_idp, local):
        ok(self.login(entra, entra_idp, attributes=self.attributes())[1])
        assert user_of(entra).pk == local.pk

    @pytest.mark.parametrize(
        'guest',
        [
            {'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name': ['a.smith_partner.com#EXT#@contoso.onmicrosoft.com']},
            {'http://schemas.microsoft.com/identity/claims/identityprovider': ['https://sts.windows.net/99999999-2222-3333-4444-555555555555/']},
            {'http://schemas.microsoft.com/identity/claims/identityprovider': ['live.com']},
        ],
    )
    def test_guest_never_links(self, entra, entra_idp, local, guest):
        ok(self.login(entra, entra_idp, attributes=self.attributes(**guest))[1])
        assert user_of(entra).pk != local.pk

    def test_guest_with_local_username_never_links(self, entra, entra_idp, local):
        attrs = self.attributes(**{f'{self.CLAIM}name': ['a.smith@contoso.com'], f'{self.MS}identity/claims/identityprovider': ['live.com']})
        ok(self.login(entra, entra_idp, attributes=attrs)[1])
        assert user_of(entra).pk != local.pk

    def test_default_name_id_without_object_id_is_refused(self, make_saml_authenticator, entra_idp):
        auth = make_saml_authenticator(idp=entra_idp, PRESET='entra_id')
        failed(self.login(auth, entra_idp, attributes={'email': ['x@contoso.com']})[1], 'provider_misconfigured')


class TestGroupsAndMaps:
    @pytest.fixture
    def maps(self, saml, organization, team, setup_managed_roles):
        AuthenticatorMap.objects.create(
            name='su', authenticator=saml, map_type='is_superuser', revoke=True, order=1, triggers={'groups': {'has_or': ['admins']}}
        )
        AuthenticatorMap.objects.create(
            name='orgadmin',
            authenticator=saml,
            map_type='role',
            role='Organization Admin',
            organization=organization.name,
            revoke=True,
            order=2,
            triggers={'groups': {'has_or': ['org-admins']}},
        )
        AuthenticatorMap.objects.create(
            name='team',
            authenticator=saml,
            map_type='team',
            team=team.name,
            organization=organization.name,
            role='Team Member',
            revoke=True,
            order=3,
            triggers={'groups': {'has_or': ['devs']}},
        )
        return saml

    def test_groups_give_superuser_org_and_team_roles(self, maps, saml_idp, organization, team):
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['admins', 'org-admins', 'devs']})[1])
        user = user_of(maps)
        assert user.is_superuser and user in organization.admin_role.members.all() and user in team.member_role.members.all()

    def test_losing_groups_removes_roles(self, maps, saml_idp, organization, team):
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['admins', 'org-admins', 'devs']})[1])
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['devs']})[1])
        user = user_of(maps)
        user.refresh_from_db()
        assert not user.is_superuser and user not in organization.admin_role.members.all() and user in team.member_role.members.all()
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': []})[1])
        assert user not in team.member_role.members.all()

    def test_multi_valued_groups_attribute(self, maps, saml_idp):
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['x', 'y', 'admins']})[1])
        assert user_of(maps).is_superuser

    def test_repeated_attribute_elements_are_merged(self, maps, saml_idp):
        browser = s.new_browser()
        _, request = s.start(browser, maps, saml_idp)
        xml = saml_idp.response_xml(request, attributes={'username': ['alice'], 'groups': ['x']})
        extra = '<saml:Attribute Name="groups"><saml:AttributeValue>admins</saml:AttributeValue></saml:Attribute>'
        xml = xml.replace('</saml:AttributeStatement>', extra + '</saml:AttributeStatement>')
        from lxml import etree

        tree = etree.fromstring(xml.encode())
        saml_idp.sign_element(tree.find('{urn:oasis:names:tc:SAML:2.0:assertion}Assertion'))
        ok(s.post_response(browser, request, saml_idp, tree))
        assert user_of(maps).is_superuser

    def test_group_matching_ignores_case(self, maps, saml_idp):
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['ADMINS']})[1])
        assert user_of(maps).is_superuser

    def test_allow_map_denies_login_and_leaves_no_user(self, saml, saml_idp):
        AuthenticatorMap.objects.create(
            name='allow', authenticator=saml, map_type='allow', revoke=True, order=1, triggers={'groups': {'has_or': ['belfry-users']}}
        )
        failed(do_login(saml, saml_idp, attributes={'username': ['alice'], 'groups': ['other']})[1], 'access_denied')
        assert not User.objects.exists() and not AuthenticatorUser.objects.exists()
        ok(do_login(saml, saml_idp, attributes={'username': ['alice'], 'groups': ['belfry-users']})[1])

    def test_attribute_trigger(self, saml, saml_idp):
        AuthenticatorMap.objects.create(
            name='su',
            authenticator=saml,
            map_type='is_superuser',
            revoke=True,
            order=1,
            triggers={'attributes': {'join_condition': 'and', 'department': {'equals': 'it'}}},
        )
        ok(do_login(saml, saml_idp, attributes={'username': ['alice'], 'department': ['it']})[1])
        assert user_of(saml).is_superuser

    def test_missing_groups_attribute_warns_and_names_it(self, saml, saml_idp, caplog):
        AuthenticatorMap.objects.create(name='a', authenticator=saml, map_type='is_superuser', triggers={'groups': {'has_or': ['x']}})
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.pipeline'):
            ok(do_login(saml, saml_idp, attributes={'username': ['alice']})[1])
        assert 'no "groups" claim' in caplog.text

    def test_no_warning_when_the_attribute_is_there(self, saml, saml_idp, caplog):
        AuthenticatorMap.objects.create(name='a', authenticator=saml, map_type='is_superuser', triggers={'groups': {'has_or': ['x']}})
        with caplog.at_level(logging.WARNING, logger='awx.external_auth.pipeline'):
            ok(do_login(saml, saml_idp, attributes={'username': ['alice'], 'groups': []})[1])
        assert 'claim at all' not in caplog.text

    def test_other_groups_attribute_name(self, make_saml_authenticator, saml_idp, organization, setup_managed_roles):
        auth = make_saml_authenticator(GROUPS_CLAIM='memberOf')
        AuthenticatorMap.objects.create(name='su', authenticator=auth, map_type='is_superuser', triggers={'groups': {'has_or': ['cn=admins']}})
        ok(do_login(auth, saml_idp, attributes={'username': ['alice'], 'memberOf': ['cn=admins']})[1])
        assert user_of(auth).is_superuser


class TestFailClosedOnRoles:
    @pytest.fixture
    def maps(self, saml, organization, setup_managed_roles):
        AuthenticatorMap.objects.create(
            name='org-admins',
            authenticator=saml,
            map_type='organization',
            organization=organization.name,
            role='Organization Admin',
            revoke=True,
            triggers={'groups': {'has_or': ['org-admins']}},
        )
        return saml

    def test_existing_user_login_is_refused(self, maps, saml_idp, organization):
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['org-admins']})[1])
        user = user_of(maps)
        with mock.patch(BREAK, side_effect=RuntimeError('database trouble')):
            browser, response = do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': []})
        failed(response, 'roles_failed')
        assert browser.get('/api/v2/me/').status_code in (401, 403)
        assert user in organization.admin_role.members.all()

    def test_new_user_is_not_left_behind(self, maps, saml_idp):
        with mock.patch(BREAK, side_effect=RuntimeError('database trouble')):
            failed(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['org-admins']})[1], 'roles_failed')
        assert not User.objects.exists() and not AuthenticatorUser.objects.exists()

    def test_login_failing_after_the_checks_can_be_tried_again(self, maps, saml_idp):
        """A failed login rolls everything back, including the used-up login state and assertion id; a new login works."""
        with mock.patch(BREAK, side_effect=RuntimeError('database trouble')):
            failed(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['org-admins']})[1], 'roles_failed')
        ok(do_login(maps, saml_idp, attributes={'username': ['alice'], 'groups': ['org-admins']})[1])


class TestPasswordsAndLocalLogin:
    def test_external_users_cannot_get_a_local_password(self, saml, saml_idp, client, admin):
        ok(do_login(saml, saml_idp)[1])
        user = user_of(saml)
        client.force_login(admin)
        resp = client.patch(f'/api/v2/users/{user.pk}/', json.dumps({'password': 'Aa1!local-password-xyz'}), content_type='application/json')
        assert resp.status_code == 400 and 'external login method' in json.dumps(resp.json()['password'])
        assert not User.objects.get(pk=user.pk).has_usable_password()

    def test_external_account_field_says_saml(self, saml, saml_idp, client, admin):
        ok(do_login(saml, saml_idp)[1])
        user = user_of(saml)
        client.force_login(admin)
        assert client.get(f'/api/v2/users/{user.pk}/').json()['external_account'] == 'saml'

    def test_local_login_is_unaffected(self, saml, saml_idp, client, admin):
        admin.set_password('Local-pw-123!')
        admin.save()
        response = client.post('/api/login/', {'username': admin.username, 'password': 'Local-pw-123!'}, secure=True)
        assert response.status_code in (200, 302) and logged_in(client)

    def test_local_login_works_when_the_identity_provider_cert_is_broken(self, saml, saml_idp, client, admin):
        Authenticator.objects.filter(pk=saml.pk).update(configuration={'IDP_CERT': 'garbage'})
        admin.set_password('Local-pw-123!')
        admin.save()
        client.post('/api/login/', {'username': admin.username, 'password': 'Local-pw-123!'}, secure=True)
        assert logged_in(client)

    def test_password_login_cannot_be_used_with_a_saml_user_name(self, saml, saml_idp, client):
        ok(do_login(saml, saml_idp)[1])
        client.post('/api/login/', {'username': 'alice', 'password': ''}, secure=True)
        assert not logged_in(client)
