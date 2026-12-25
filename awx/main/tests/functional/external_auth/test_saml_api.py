"""Configuration through the API, SP metadata, the login request, encrypted assertions, secrets and audit for the SAML plugin."""

import base64
import json
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from ansible_base.authentication.models import Authenticator, AuthenticatorUser
from awx.external_auth.secrets import _fernet
from awx.main.models import ActivityStream
from awx.main.tests.functional.external_auth import saml_support as s
from awx.main.tests.functional.external_auth.conftest import SAML, SP_BASE
from awx.main.tests.functional.external_auth.fake_saml_idp import make_key_and_cert
from awx.main.tests.functional.external_auth.test_login import failed, ok
from awx.main.tests.functional.external_auth.test_saml_login import do_login, user_of

pytestmark = pytest.mark.django_db


def post(client, url, data):
    return client.post(url, json.dumps(data), content_type='application/json')


def patch(client, url, data):
    return client.patch(url, json.dumps(data), content_type='application/json')


@pytest.fixture
def api(client, admin, sp_settings):
    client.force_login(admin)
    return client


def body(saml_idp, **config):
    configuration = {'IDP_ENTITY_ID': saml_idp.entity_id, 'IDP_SSO_URL': saml_idp.sso_url, 'IDP_CERT': saml_idp.cert}
    configuration.update(config)
    return {'name': 'Corporate SAML', 'type': SAML, 'enabled': True, 'configuration': configuration}


class TestPluginAndDefaults:
    def test_plugin_is_listed_with_its_schema(self, api):
        plugins = {p['type']: p for p in api.get('/api/v2/authenticator_plugins/').json()['authenticators']}
        assert SAML in plugins and plugins[SAML]['display_name'] == 'SAML'
        fields = {f['name']: f for f in plugins[SAML]['configuration_schema']}
        for name in (
            'PRESET',
            'IDP_ENTITY_ID',
            'IDP_SSO_URL',
            'IDP_CERT',
            'IDP_CERT_2',
            'SP_ENTITY_ID',
            'SP_PUBLIC_CERT',
            'SP_PRIVATE_KEY',
            'UID_ATTRIBUTE',
            'ATTR_USERNAME',
            'ATTR_EMAIL',
            'ATTR_FIRST_NAME',
            'ATTR_LAST_NAME',
            'GROUPS_CLAIM',
            'CALLBACK_URL',
            'LINK_EXISTING_USERS',
            'SIGN_REQUESTS',
        ):
            assert name in fields, name
        assert fields['IDP_ENTITY_ID']['required'] and fields['IDP_SSO_URL']['required'] and fields['IDP_CERT']['required']
        assert not fields['IDP_CERT_2']['required'] and not fields['SP_PRIVATE_KEY']['required']
        for dangerous in ('SECURITY_CONFIG', 'SP_EXTRA', 'ADDITIONAL_UNVERIFIED_ARGS', 'WANT_ASSERTIONS_SIGNED'):
            assert dangerous not in fields

    def test_create_fills_in_urls_from_the_tower_url(self, api, saml_idp):
        resp = post(api, '/api/v2/authenticators/', body(saml_idp))
        assert resp.status_code == 201, resp.content
        data = resp.json()
        acs = f'{SP_BASE}/api/social/complete/{data["slug"]}/'
        assert data['configuration']['CALLBACK_URL'] == acs and data['configuration']['SP_ENTITY_ID'] == acs
        assert data['related']['metadata'] == f'/api/v2/authenticators/{data["id"]}/metadata/'
        assert data['sso_login_url'] == f'/api/social/login/{data["slug"]}/'
        assert data['configuration']['PRESET'] == 'custom' and data['configuration']['ATTR_EMAIL'] == 'email'

    def test_presets_fill_in_the_attribute_names(self, api, saml_idp):
        cfg = post(api, '/api/v2/authenticators/', body(saml_idp, PRESET='entra_id')).json()['configuration']
        assert cfg['ATTR_EMAIL'] == 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress'
        assert cfg['ATTR_USERNAME'] == 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name'
        assert cfg['GROUPS_CLAIM'] == 'http://schemas.microsoft.com/ws/2008/06/identity/claims/groups'
        assert cfg['UID_ATTRIBUTE'] == 'http://schemas.microsoft.com/identity/claims/objectidentifier'
        cfg = post(api, '/api/v2/authenticators/', dict(body(saml_idp, PRESET='okta'), name='okta')).json()['configuration']
        assert (cfg['ATTR_EMAIL'], cfg['ATTR_FIRST_NAME'], cfg['GROUPS_CLAIM']) == ('email', 'firstName', 'groups') and 'UID_ATTRIBUTE' not in cfg

    def test_explicit_names_win_over_the_preset(self, api, saml_idp):
        cfg = post(api, '/api/v2/authenticators/', body(saml_idp, PRESET='entra_id', ATTR_EMAIL='mail', GROUPS_CLAIM='roles')).json()['configuration']
        assert cfg['ATTR_EMAIL'] == 'mail' and cfg['GROUPS_CLAIM'] == 'roles'

    @pytest.mark.parametrize('name', ['SECURITY_CONFIG', 'ADDITIONAL_UNVERIFIED_ARGS', 'WANT_ASSERTIONS_SIGNED', 'SP_EXTRA', 'ENABLED_IDPS'])
    def test_options_that_would_weaken_the_checks_do_not_exist(self, api, saml_idp, name):
        resp = post(api, '/api/v2/authenticators/', body(saml_idp, **{name: {'strict': False}}))
        assert resp.status_code == 400 and name in resp.json() and 'not a supported configuration option' in json.dumps(resp.json())

    @pytest.mark.parametrize(
        'change,field',
        [
            ({'IDP_SSO_URL': 'http://idp.example.com/sso'}, 'IDP_SSO_URL'),
            ({'IDP_CERT': 'not a certificate'}, 'IDP_CERT'),
            ({'IDP_CERT_2': 'AAAA'}, 'IDP_CERT_2'),
            ({'SIGN_REQUESTS': True}, 'SIGN_REQUESTS'),
            ({'WANT_ENCRYPTED_ASSERTIONS': True}, 'WANT_ENCRYPTED_ASSERTIONS'),
            ({'PRESET': 'nothing'}, 'PRESET'),
        ],
    )
    def test_invalid_configuration(self, api, saml_idp, change, field):
        resp = post(api, '/api/v2/authenticators/', body(saml_idp, **change))
        assert resp.status_code == 400 and field in json.dumps(resp.json()), resp.content

    def test_bare_base64_certificate_is_accepted_and_stored_as_pem(self, api, saml_idp):
        bare = ''.join(saml_idp.cert.splitlines()[1:-1])
        resp = post(api, '/api/v2/authenticators/', body(saml_idp, IDP_CERT=bare))
        assert resp.status_code == 201, resp.content
        assert Authenticator.objects.get(pk=resp.json()['id']).configuration['IDP_CERT'].startswith('-----BEGIN CERTIFICATE-----')

    def test_only_superusers_manage_it(self, client, rando, saml_idp, sp_settings):
        client.force_login(rando)
        assert post(client, '/api/v2/authenticators/', body(saml_idp)).status_code == 403


class TestSpKey:
    @pytest.fixture
    def sp(self):
        return make_key_and_cert('belfry-sp')

    def create(self, api, saml_idp, sp, **extra):
        key, cert = sp
        return post(api, '/api/v2/authenticators/', body(saml_idp, SP_PUBLIC_CERT=cert, SP_PRIVATE_KEY=key.decode(), **extra))

    def test_key_is_encrypted_at_rest_and_never_returned(self, api, saml_idp, sp, settings):
        resp = self.create(api, saml_idp, sp)
        assert resp.status_code == 201, resp.content
        data = resp.json()
        assert data['configuration']['SP_PRIVATE_KEY'] == '$encrypted$' and 'PRIVATE KEY' not in json.dumps(data)
        raw = Authenticator.objects.filter(pk=data['id']).values_list('configuration', flat=True).get()['SP_PRIVATE_KEY']
        assert 'PRIVATE KEY' not in raw and _fernet(settings.SECRET_KEY).decrypt_string(raw) == sp[0].decode().strip()
        assert 'PRIVATE KEY' not in api.get(f'/api/v2/authenticators/{data["id"]}/').content.decode()

    def test_placeholder_keeps_the_key(self, api, saml_idp, sp):
        data = self.create(api, saml_idp, sp).json()
        cfg = data['configuration']
        cfg['IDP_ENTITY_ID'] = 'https://changed.example.com/'
        assert patch(api, f'/api/v2/authenticators/{data["id"]}/', {'configuration': cfg}).status_code == 200
        assert Authenticator.objects.get(pk=data['id']).configuration['SP_PRIVATE_KEY'] == sp[0].decode().strip()

    def test_key_must_belong_to_the_certificate(self, api, saml_idp, sp):
        other_key, _ = make_key_and_cert('other')
        resp = post(api, '/api/v2/authenticators/', body(saml_idp, SP_PUBLIC_CERT=sp[1], SP_PRIVATE_KEY=other_key.decode()))
        assert resp.status_code == 400 and 'SP_PRIVATE_KEY' in json.dumps(resp.json())

    def test_key_without_certificate_and_certificate_without_key(self, api, saml_idp, sp):
        assert post(api, '/api/v2/authenticators/', body(saml_idp, SP_PRIVATE_KEY=sp[0].decode())).status_code == 400
        assert post(api, '/api/v2/authenticators/', body(saml_idp, SP_PUBLIC_CERT=sp[1])).status_code == 400

    def test_audit_does_not_contain_the_key(self, api, saml_idp, sp):
        data = self.create(api, saml_idp, sp).json()
        assert patch(api, f'/api/v2/authenticators/{data["id"]}/', {'enabled': False, 'configuration': data['configuration']}).status_code == 200
        changes = ' '.join(e.changes for e in ActivityStream.objects.filter(object1='authenticator'))
        assert 'PRIVATE KEY' not in changes and '$encrypted$' in changes

    def test_signed_login_request(self, api, saml_idp, sp):
        data = self.create(api, saml_idp, sp, SIGN_REQUESTS=True).json()
        auth = Authenticator.objects.get(pk=data['id'])
        browser = s.new_browser()
        _, request = s.start(browser, auth, saml_idp)
        assert request['signed'] and request['query']['SigAlg'] == ['http://www.w3.org/2001/04/xmldsig-more#rsa-sha256']
        query = urlsplit(browser.log and browser.get(f'/api/social/login/{auth.slug}/')['Location']).query
        signed_part = '&'.join(p for p in query.split('&') if not p.startswith('Signature='))
        signature = base64.b64decode(request['query']['Signature'][0])
        # re-read from the first request, whose signature we hold
        first = f'SAMLRequest={_quote(request["query"]["SAMLRequest"][0])}&RelayState={_quote(request["relay_state"])}&SigAlg={_quote(request["query"]["SigAlg"][0])}'
        from cryptography import x509

        public = x509.load_pem_x509_certificate(sp[1].encode()).public_key()
        public.verify(signature, first.encode(), padding.PKCS1v15(), hashes.SHA256())
        assert signed_part

    def test_unsigned_login_request_by_default(self, saml, saml_idp):
        _, request = s.start(s.new_browser(), saml, saml_idp)
        assert not request['signed']
        assert (
            'AllowCreate' in request['xml'] and request['acs'] == saml.configuration['CALLBACK_URL'] and request['issuer'] == saml.configuration['SP_ENTITY_ID']
        )
        assert request['destination'] == saml_idp.sso_url and 'RequestedAuthnContext' not in request['xml']

    def test_login_request_asks_for_a_persistent_name_id_without_user_id_attribute(self, saml, saml_idp):
        _, request = s.start(s.new_browser(), saml, saml_idp)
        assert 'Format="urn:oasis:names:tc:SAML:2.0:nameid-format:persistent"' in request['xml']

    def test_login_request_keeps_unspecified_with_a_user_id_attribute(self, make_saml_authenticator, saml_idp):
        auth = make_saml_authenticator(UID_ATTRIBUTE='immutable-id')
        _, request = s.start(s.new_browser(), auth, saml_idp)
        assert 'Format="urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified"' in request['xml']

    def test_user_id_is_still_the_persistent_name_id(self, saml, saml_idp):
        ok(do_login(saml, saml_idp, name_id='persistent-id-7')[1])
        assert AuthenticatorUser.objects.get(provider=saml).uid == 'persistent-id-7'

    def test_encrypted_assertion_is_decrypted_and_validated(self, api, saml_idp, sp):
        data = self.create(api, saml_idp, sp, WANT_ENCRYPTED_ASSERTIONS=True).json()
        auth = Authenticator.objects.get(pk=data['id'])
        browser = s.new_browser()
        _, request = s.start(browser, auth, saml_idp)
        tree = saml_idp.signed_response(request, attributes=s.ATTRIBUTES)
        encrypted = saml_idp.encrypt_assertion(tree, sp[1])
        assert b'EncryptedAssertion' in etree.tostring(encrypted) and b'alice' not in etree.tostring(encrypted)
        ok(s.post_response(browser, request, saml_idp, encrypted))
        assert user_of(auth).username == 'alice'

    def test_plain_assertion_is_refused_when_encryption_is_required(self, api, saml_idp, sp):
        auth = Authenticator.objects.get(pk=self.create(api, saml_idp, sp, WANT_ENCRYPTED_ASSERTIONS=True).json()['id'])
        failed(do_login(auth, saml_idp)[1], 'invalid_token')

    def test_encrypted_assertion_is_refused_without_a_key(self, saml, saml_idp, sp):
        browser = s.new_browser()
        _, request = s.start(browser, saml, saml_idp)
        encrypted = saml_idp.encrypt_assertion(saml_idp.signed_response(request, attributes=s.ATTRIBUTES), sp[1])
        failed(s.post_response(browser, request, saml_idp, encrypted), 'invalid_token')


def _quote(value):
    from urllib.parse import quote

    return quote(value, safe='')


class TestMetadata:
    def test_public_metadata_for_the_identity_provider(self, saml, client):
        resp = client.get(f'/api/v2/authenticators/{saml.pk}/metadata/', secure=True)
        assert resp.status_code == 200 and resp['Content-Type'].startswith('application/samlmetadata+xml')
        root = etree.fromstring(resp.content)
        ns = {'md': 'urn:oasis:names:tc:SAML:2.0:metadata'}
        assert root.get('entityID') == saml.configuration['SP_ENTITY_ID']
        acs = root.xpath('//md:AssertionConsumerService', namespaces=ns)[0]
        assert acs.get('Location') == saml.configuration['CALLBACK_URL'] and acs.get('Binding') == 'urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST'
        assert not root.xpath('//md:KeyDescriptor', namespaces=ns)  # no SP certificate configured

    def test_certificate_is_in_the_metadata_key_is_not(self, api, saml_idp, client):
        key, cert = make_key_and_cert('sp')
        data = post(api, '/api/v2/authenticators/', body(saml_idp, SP_PUBLIC_CERT=cert, SP_PRIVATE_KEY=key.decode())).json()
        resp = client.get(data['related']['metadata'], secure=True)
        assert resp.status_code == 200
        text = resp.content.decode()
        assert ''.join(cert.splitlines()[1:-1]) in text and 'PRIVATE' not in text

    def test_other_types_and_unknown_ids_are_404(self, saml, make_authenticator, idp, client):
        oidc = make_authenticator(idp=idp)
        assert client.get(f'/api/v2/authenticators/{oidc.pk}/metadata/', secure=True).status_code == 404
        assert client.get('/api/v2/authenticators/99999/metadata/', secure=True).status_code == 404

    def test_metadata_does_not_need_a_login(self, saml, client):
        assert client.get(f'/api/v2/authenticators/{saml.pk}/metadata/', secure=True).status_code == 200
        assert client.get('/api/v2/authenticators/', secure=True).status_code in (401, 403)

    def test_ui_login_page_lists_the_saml_button(self, saml, client):
        entry = next(e for e in client.get('/api/v2/ui_auth/', secure=True).json()['ssos'] if e['login_url'].endswith(f'/{saml.slug}/'))
        assert entry['type'] == 'saml'


class TestSamlTablesAreNotReachable:
    """SamlLoginState and SamlSeenAssertion hold request ids and assertion ids: no user may filter through or read them."""

    def test_filter_guard_covers_the_app(self):
        from awx.external_auth import filters

        assert 'external_auth' in filters.RESTRICTED_APP_LABELS

        class Stub:  # a model with a relation into the app, as a future migration could add
            class _meta:
                @staticmethod
                def get_field(name):
                    from awx.external_auth.models import SamlLoginState

                    return type('F', (), {'related_model': SamlLoginState})()

        assert filters.goes_through_restricted_model(Stub, 'saml_state__state__startswith')

    def test_no_model_has_a_relation_to_them(self):
        from django.apps import apps

        for model in apps.get_models():
            for field in model._meta.get_fields():
                related = getattr(field, 'related_model', None)
                assert related is None or related._meta.app_label != 'external_auth', f'{model} -> {related}'

    @pytest.mark.parametrize('query', ['samlloginstate__state=x', 'samlseenassertion__assertion_id=x', 'order_by=samlloginstate__state'])
    def test_normal_users_cannot_filter_through_them(self, client, rando, query):
        client.force_login(rando)
        resp = client.get(f'/api/v2/users/?{query}')
        assert resp.status_code in (400, 403) or resp.json().get('count') == 0

    def test_no_api_endpoint_exposes_them(self, client, admin):
        client.force_login(admin)
        listing = json.dumps(client.get('/api/v2/').json())
        assert 'samllogin' not in listing and 'seen_assertion' not in listing
        for path in ('/api/v2/saml_login_states/', '/api/v2/samlloginstate/', '/api/v2/samlseenassertions/'):
            assert client.get(path).status_code == 404
