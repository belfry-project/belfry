"""Login round trips against a fake OIDC provider that signs real JWTs."""

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import AuthenticatorUser

from awx.main.tests.functional.external_auth.conftest import ENTRA, OKTA, OIDC, TENANT

pytestmark = pytest.mark.django_db


def ok(resp):
    assert resp.status_code == 302, resp.content
    assert 'auth_failed' not in resp['Location'], resp['Location']
    return resp


def failed(resp, code=None):
    assert resp.status_code == 302, resp.content
    assert 'auth_failed' in resp['Location'], resp['Location']
    if code:
        assert resp['Location'] == f'/?auth_failed={code}', resp['Location']
    return resp


def logged_in(client):
    return client.get('/api/v2/me/').status_code == 200


class TestFirstLogin:
    def test_creates_user_with_session(self, client, idp, authenticator):
        resp = ok(idp.login(client, authenticator))
        assert resp['Location'] == '/'
        user = User.objects.get(username='alice')
        assert user.email == 'alice@example.com'
        assert (user.first_name, user.last_name) == ('Alice', 'Example')
        assert not user.has_usable_password()
        assert user.last_login is not None
        assert not user.is_superuser
        link = AuthenticatorUser.objects.get(user=user)
        assert link.uid == 'user-1' and link.provider_id == authenticator.slug
        assert logged_in(client)
        assert client.cookies['userLoggedIn'].value == 'true'
        assert resp['X-API-Session-Cookie-Name'] == 'awx_sessionid'
        me = client.get('/api/v2/me/').json()
        assert me['results'][0]['username'] == 'alice'

    def test_no_tokens_stored(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        link = AuthenticatorUser.objects.get()
        text = str(link.extra_data)
        assert 'at-' not in text and 'id_token' not in text and 'access_token' not in text
        assert link.extra_data['iss'] == idp.issuer

    def test_second_login_same_user_even_after_changes_at_provider(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        first = User.objects.get(username='alice')
        client.logout()
        ok(idp.login(client, authenticator, preferred_username='alice.renamed', email='alice.new@example.com', name='Alice Renamed'))
        assert User.objects.count() == 1
        first.refresh_from_db()
        assert first.username == 'alice'  # username never changes after creation
        assert first.email == 'alice.new@example.com'
        assert first.last_name == 'Renamed'
        assert AuthenticatorUser.objects.count() == 1
        assert logged_in(client)

    def test_different_provider_user_is_different_user(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        client.logout()
        ok(idp.login(client, authenticator, sub='user-2', preferred_username='bob', email='bob@example.com'))
        assert sorted(User.objects.values_list('username', flat=True)) == ['alice', 'bob']

    def test_existing_session_of_another_user_is_not_linked(self, client, idp, authenticator, admin):
        """A logged in local admin who completes an SSO login must not get the SSO identity attached to the admin account."""
        client.force_login(admin)
        ok(idp.login(client, authenticator))
        assert not AuthenticatorUser.objects.filter(user=admin).exists()
        assert AuthenticatorUser.objects.get().user.username == 'alice'
        assert client.get('/api/v2/me/').json()['results'][0]['username'] == 'alice'


class TestNoTakeover:
    def test_email_of_local_superuser_does_not_link(self, client, idp, authenticator, admin):
        admin.email = 'alice@example.com'
        admin.save()
        ok(idp.login(client, authenticator))
        new = AuthenticatorUser.objects.get().user
        assert new.pk != admin.pk and not new.is_superuser
        assert not AuthenticatorUser.objects.filter(user=admin).exists()
        assert client.get('/api/v2/me/').json()['results'][0]['username'] == new.username

    def test_username_of_local_user_does_not_link(self, client, idp, authenticator, rando):
        User.objects.filter(pk=rando.pk).update(username='alice')
        ok(idp.login(client, authenticator))
        new = AuthenticatorUser.objects.get().user
        assert new.pk != rando.pk
        assert new.username.startswith('alice-') and new.username != 'alice'

    def test_username_collision_ignores_case(self, client, idp, authenticator, rando):
        User.objects.filter(pk=rando.pk).update(username='ALICE')
        ok(idp.login(client, authenticator))
        assert AuthenticatorUser.objects.get().user.username.startswith('alice-')

    def test_username_equal_to_someone_elses_uid_cannot_log_in_as_them(self, client, idp, authenticator):
        """The library looked up links by [username, uid]; here only the uid counts."""
        ok(idp.login(client, authenticator, sub='victim-uid'))
        victim = AuthenticatorUser.objects.get().user
        client.logout()
        ok(idp.login(client, authenticator, sub='attacker', preferred_username='victim-uid'))
        attacker = AuthenticatorUser.objects.get(uid='attacker').user
        assert attacker.pk != victim.pk
        assert client.get('/api/v2/me/').json()['results'][0]['username'] == attacker.username

    def test_system_username_setting_none_does_not_crash(self, client, idp, authenticator, settings):
        settings.SYSTEM_USERNAME = None
        ok(idp.login(client, authenticator))

    def test_system_username_cannot_be_taken(self, client, idp, authenticator, settings):
        settings.SYSTEM_USERNAME = 'alice'
        ok(idp.login(client, authenticator))
        assert AuthenticatorUser.objects.get().user.username != 'alice'

    def test_link_does_not_move_when_user_gets_password_later(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        client.logout()
        user = AuthenticatorUser.objects.get().user
        user.set_password('pw')
        user.save()
        ok(idp.login(client, authenticator))  # the link is by uid, still the same account
        assert AuthenticatorUser.objects.get().user.pk == user.pk


class TestOptInLinking:
    @pytest.fixture
    def linking(self, make_authenticator, idp):
        return make_authenticator(OIDC, idp, LINK_EXISTING_USERS=True)

    @pytest.fixture
    def migrated(self, db):
        user = User(username='alice', email='alice@example.com')
        user.set_unusable_password()
        user.save()
        return user

    def test_links_by_username(self, client, idp, linking, migrated):
        ok(idp.login(client, linking, email='other@example.com'))
        assert AuthenticatorUser.objects.get().user.pk == migrated.pk
        assert User.objects.count() == 1

    def test_links_by_verified_email(self, client, idp, linking, migrated):
        ok(idp.login(client, linking, preferred_username='someone-else'))
        assert AuthenticatorUser.objects.get().user.pk == migrated.pk

    def test_unverified_email_does_not_link(self, client, idp, linking, migrated):
        ok(idp.login(client, linking, preferred_username='someone-else', email_verified=False))
        assert AuthenticatorUser.objects.get().user.pk != migrated.pk
        client.logout()
        ok(idp.login(client, linking, sub='u3', preferred_username='third', email_verified=None))
        assert AuthenticatorUser.objects.get(uid='u3').user.pk != migrated.pk

    def test_default_off(self, client, idp, authenticator, migrated):
        ok(idp.login(client, authenticator))
        assert AuthenticatorUser.objects.get().user.pk != migrated.pk

    @pytest.mark.parametrize('change', ['password', 'superuser', 'auditor', 'linked', 'inactive'])
    def test_conditions(self, client, idp, linking, migrated, make_authenticator, change):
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
            other = make_authenticator(OKTA, idp, name='other')
            AuthenticatorUser.objects.create(user=migrated, uid='x', provider=other)
        ok(idp.login(client, linking))
        link = AuthenticatorUser.objects.get(provider=linking)
        assert link.user.pk != migrated.pk
        migrated.refresh_from_db()
        assert migrated.is_superuser == (change == 'superuser')

    def test_ambiguous_match_does_not_link(self, client, idp, linking, migrated):
        second = User(username='other-name', email='alice@example.com')
        second.set_unusable_password()
        second.save()
        ok(idp.login(client, linking))
        assert AuthenticatorUser.objects.get().user.pk not in (migrated.pk, second.pk)

    def test_blank_password_counts_as_no_password(self, client, idp, linking, migrated):
        User.objects.filter(pk=migrated.pk).update(password='')
        ok(idp.login(client, linking))
        assert AuthenticatorUser.objects.get().user.pk == migrated.pk


class TestTokenChecks:
    def test_wrong_issuer(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, iss='https://evil.example.com'))
        assert not User.objects.exists()

    def test_wrong_audience(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, aud='another-client'))
        assert not User.objects.exists()

    def test_missing_nonce(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, token_overrides={'drop_nonce': True}))
        assert not User.objects.exists()

    def test_wrong_nonce(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, nonce='not-the-nonce'))
        assert not User.objects.exists()

    def test_expired(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, exp=1_000_000, iat=999_000, nbf=None))
        assert not User.objects.exists()

    def test_old_iat(self, client, idp, authenticator):
        import time

        failed(idp.login(client, authenticator, iat=int(time.time()) - 4000))
        assert not User.objects.exists()

    def test_bad_signature(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, sign_key=idp.other_key))
        assert not User.objects.exists()

    def test_alg_none(self, client, idp, authenticator):
        import jwt

        claims = idp.base_claims()
        token = jwt.encode(claims, key=None, algorithm='none', headers={'kid': idp.kid})
        idp.sign = lambda *a, **k: token
        failed(idp.login(client, authenticator, claims=claims))
        assert not User.objects.exists()

    def test_hmac_with_public_key_as_secret(self, client, idp, authenticator):
        """Classic algorithm confusion: HS256 token "signed" with the published public key as the secret."""
        import base64

        from cryptography.hazmat.primitives import serialization

        public_pem = idp.key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)

        def b64(data):
            return base64.urlsafe_b64encode(data).rstrip(b'=')

        claims = idp.base_claims()
        claims['nonce'] = None  # filled below once known
        idp.sign = lambda c, **k: self._forge(b64, public_pem, c, idp.kid)
        failed(idp.login(client, authenticator))
        assert not User.objects.exists()

    @staticmethod
    def _forge(b64, key, claims, kid):
        import hashlib
        import hmac
        import json

        head = b64(json.dumps({'alg': 'HS256', 'typ': 'JWT', 'kid': kid}).encode())
        body = b64(json.dumps(claims).encode())
        sig = b64(hmac.new(key, head + b'.' + body, hashlib.sha256).digest())
        return (head + b'.' + body + b'.' + sig).decode()

    def test_unknown_key_id(self, client, idp, authenticator):
        idp.kid = 'key-1'
        original = idp.sign
        idp.sign = lambda claims, **k: original(claims, kid='unknown-key')
        failed(idp.login(client, authenticator))
        assert not User.objects.exists()

    def test_wrong_state(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, state_override='forged'))
        assert not User.objects.exists()

    def test_authorized_party(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, aud=['belfry-client', 'other'], azp=None))
        assert not User.objects.exists()
        failed(idp.login(client, authenticator, azp='other-client'))

    def test_userinfo_for_other_subject(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, userinfo={'sub': 'somebody-else', 'preferred_username': 'admin'}))
        assert not User.objects.exists()

    def test_discovery_with_other_issuer(self, client, idp, authenticator):
        idp.discovery_issuer = 'https://evil.example.com'
        resp = idp.start(client, authenticator)
        failed(resp, 'provider_misconfigured')

    def test_code_cannot_be_replayed(self, client, idp, authenticator):
        resp = idp.start(client, authenticator)
        from urllib.parse import parse_qs, urlsplit

        params = {k: v[0] for k, v in parse_qs(urlsplit(resp['Location']).query).items()}
        idp.pending_nonce = params['nonce']
        code = idp.prepare()
        url = f'/api/social/complete/{authenticator.slug}/'
        ok(client.get(url, {'code': code, 'state': params['state']}))
        client.logout()
        failed(client.get(url, {'code': code, 'state': params['state']}))

    def test_pkce_and_state_sent(self, client, idp, authenticator):
        ok(idp.login(client, authenticator))
        params = idp.last_authorization_request
        assert params['code_challenge_method'] == 'S256' and params['code_challenge']
        assert params['state'] and params['nonce']
        assert params['redirect_uri'] == f'https://belfry.example.org/api/social/complete/{authenticator.slug}/'
        assert idp.last_token_request['code_verifier']
        assert 'openid' in params['scope'].split()


class TestEntra:
    @pytest.fixture
    def entra(self, make_authenticator, entra_idp):
        return make_authenticator(ENTRA, entra_idp)

    def claims(self, **kw):
        base = dict(
            tid=TENANT, oid='oid-1', ver='2.0', preferred_username='alice@contoso.com', email='alice@contoso.com', email_verified=None, sub='pairwise-sub'
        )
        base.update(kw)
        return base

    def test_login_uses_oid_and_id_token_username_without_userinfo(self, client, entra_idp, entra):
        ok(entra_idp.login(client, entra, **self.claims(groups=['g-1'])))
        link = AuthenticatorUser.objects.get()
        assert link.uid == 'oid-1'
        assert link.user.username == 'alice@contoso.com'
        assert not any('userinfo' in url for _m, url in entra_idp.calls)
        assert link.extra_data['tid'] == TENANT

    def test_uses_tenant_specific_v2_endpoints(self, client, entra_idp, entra):
        ok(entra_idp.login(client, entra, **self.claims()))
        assert any(f'/{TENANT}/v2.0/.well-known/openid-configuration' in url for _m, url in entra_idp.calls)

    def test_wrong_tenant_refused(self, client, entra_idp, entra):
        failed(entra_idp.login(client, entra, **self.claims(tid='99999999-2222-3333-4444-555555555555')), 'wrong_tenant')
        assert not User.objects.exists()

    def test_wrong_issuer_tenant_refused(self, client, entra_idp, entra):
        failed(entra_idp.login(client, entra, **self.claims(iss='https://login.microsoftonline.com/99999999-2222-3333-4444-555555555555/v2.0')))
        assert not User.objects.exists()

    @pytest.mark.parametrize('overage', [{'_claim_names': {'groups': 'src1'}, '_claim_sources': {'src1': {'endpoint': 'x'}}}, {'hasgroups': True}])
    def test_groups_overage_refused_with_message(self, client, entra_idp, entra, overage):
        failed(entra_idp.login(client, entra, **self.claims(**overage)), 'groups_overage')
        assert not User.objects.exists()

    def test_overage_does_not_strip_roles_of_existing_user(self, client, entra_idp, entra, setup_managed_roles, organization):
        from ansible_base.authentication.models import AuthenticatorMap

        AuthenticatorMap.objects.create(
            name='admins',
            authenticator=entra,
            map_type='organization',
            organization=organization.name,
            role='Organization Admin',
            triggers={'groups': {'has_or': ['g-1']}},
        )
        ok(entra_idp.login(client, entra, **self.claims(groups=['g-1'])))
        user = AuthenticatorUser.objects.get().user
        assert user in organization.admin_role.members.all()
        client.logout()
        failed(entra_idp.login(client, entra, **self.claims(_claim_names={'groups': 'src1'})), 'groups_overage')
        assert user in organization.admin_role.members.all()

    def test_tenant_id_must_be_guid(self, admin, client):
        client.force_login(admin)
        resp = client.post(
            '/api/v2/authenticators/',
            {'name': 'e', 'type': ENTRA, 'enabled': False, 'configuration': {'TENANT_ID': 'common', 'KEY': 'k', 'SECRET': 's'}},
            content_type='application/json',
        )
        assert resp.status_code == 400 and 'TENANT_ID' in str(resp.json())


class TestOkta:
    @pytest.fixture
    def okta(self, make_authenticator, idp):
        return make_authenticator(OKTA, idp)

    def test_login_merges_userinfo_and_id_token(self, client, idp, okta, setup_managed_roles, organization):
        from ansible_base.authentication.models import AuthenticatorMap

        AuthenticatorMap.objects.create(
            name='o',
            authenticator=okta,
            map_type='organization',
            organization=organization.name,
            role='Organization Member',
            triggers={'groups': {'has_or': ['from-userinfo']}},
        )
        AuthenticatorMap.objects.create(
            name='o2',
            authenticator=okta,
            map_type='organization',
            organization=organization.name,
            role='Organization Admin',
            triggers={'groups': {'has_or': ['from-token']}},
        )
        ok(idp.login(client, okta, groups=['from-token'], userinfo={'sub': 'user-1', 'groups': ['from-userinfo']}))
        user = AuthenticatorUser.objects.get().user
        assert user in organization.member_role.members.all()
        assert user in organization.admin_role.members.all()

    def test_uid_is_sub(self, client, idp, okta):
        ok(idp.login(client, okta, sub='00u123'))
        assert AuthenticatorUser.objects.get().uid == '00u123'

    def test_scopes_include_groups(self, client, idp, okta):
        ok(idp.login(client, okta))
        assert 'groups' in idp.last_authorization_request['scope'].split()
