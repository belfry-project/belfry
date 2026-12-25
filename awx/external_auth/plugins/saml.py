"""SAML 2.0 web browser SSO for Okta, Microsoft Entra ID and other identity providers.

Not the library `saml` plugin (and not social-core's SAMLAuth.auth_complete): see _saml.py for what is checked, and the notes
below for how the callback works.

How the callback finds the login it belongs to
    The identity provider sends the user back with a cross-site POST (HTTP-POST binding). Browsers do not send the session
    cookie (SameSite=Lax) with such a request, so nothing in the session can be used. social-core puts the *session id* into
    RelayState to get around this; that would hand a credential of the browser to the identity provider and is not used here.
    Instead, when the login starts, a row is stored in the database (shared by all processes and pods) with the id of the
    AuthnRequest, and the browser gets a cookie holding a random secret (SameSite=None, Secure, HttpOnly, only sent to the ACS URL).
    RelayState only carries the random id of the row. A response is accepted only if row and cookie belong together, the row is
    used up by it, and the response answers exactly that AuthnRequest. This also stops login CSRF: a response made for an
    attacker's login, posted from a victim's browser, finds no cookie.
"""

import logging
import re
from urllib.parse import urlsplit

from django.db import transaction
from django.urls import re_path
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from onelogin.saml2.auth import OneLogin_Saml2_Auth
from onelogin.saml2.errors import OneLogin_Saml2_Error
from onelogin.saml2.settings import OneLogin_Saml2_Settings
from rest_framework.serializers import ValidationError
from social_core.backends.base import BaseAuth

from django.http import HttpResponse, HttpResponseNotFound
from django.views import View

from ansible_base.authentication.authenticator_plugins.base import AbstractAuthenticatorPlugin
from ansible_base.authentication.models import Authenticator
from ansible_base.lib.serializers.fields import BooleanField, CharField, ChoiceField, PrivateKey, URLField
from ansible_base.lib.utils.response import get_relative_url

from awx.external_auth import errors
from awx.external_auth.models import SamlLoginState, SamlSeenAssertion
from awx.external_auth.plugins import _saml
from awx.external_auth.plugins._common import PLACEHOLDER_HOSTS, ExternalLoginConfiguration, ExternalLoginMixin, check_https, url_base_message

logger = logging.getLogger('awx.external_auth.saml')

COOKIE_PREFIX = 'belfry_saml_'
COOKIE_MAX_AGE = 600

PRESETS = {
    # Okta has no fixed attribute names: these are the names the setup guide tells the administrator to create.
    'okta': {
        'ATTR_USERNAME': 'username',
        'ATTR_EMAIL': 'email',
        'ATTR_FIRST_NAME': 'firstName',
        'ATTR_LAST_NAME': 'lastName',
        'GROUPS_CLAIM': 'groups',
        'UID_ATTRIBUTE': None,  # Name ID format "Persistent"
    },
    # Claim URIs that Entra ID sends by default.
    'entra_id': {
        'ATTR_USERNAME': 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name',
        'ATTR_EMAIL': 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress',
        'ATTR_FIRST_NAME': 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname',
        'ATTR_LAST_NAME': 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname',
        'GROUPS_CLAIM': 'http://schemas.microsoft.com/ws/2008/06/identity/claims/groups',
        # The default Name ID of Entra is the user principal name, which changes when a user is renamed: use the object id.
        'UID_ATTRIBUTE': 'http://schemas.microsoft.com/identity/claims/objectidentifier',
    },
}
PRESETS['custom'] = dict(PRESETS['okta'])
ENTRA_IDENTITY_PROVIDER = 'http://schemas.microsoft.com/identity/claims/identityprovider'


class SamlCertificateField(CharField):
    """PEM certificate, or the bare base64 body as shown by the identity provider."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not value.strip():
            return ''
        try:
            _saml.load_certificate(value)
        except Exception as exc:
            raise ValidationError(_('This is not a valid X.509 certificate: %(error)s') % {'error': exc.__class__.__name__}) from exc
        return _saml.to_pem(value)


class SamlConfiguration(ExternalLoginConfiguration):
    documentation_url = 'https://docs.oasis-open.org/security/saml/v2.0/saml-profiles-2.0-os.pdf'

    PRESET = ChoiceField(
        help_text=_(
            'Fills in the attribute names that are not set. okta: the names of the setup guide (username, email, firstName, lastName, groups). '
            'entra_id: the claim URIs of Microsoft Entra ID, and the object id as user id. custom: like okta.'
        ),
        choices=list(PRESETS),
        default='custom',
        required=False,
        ui_field_label=_('Identity provider type'),
    )
    IDP_ENTITY_ID = CharField(
        help_text=_('Entity ID (issuer) of the identity provider. Okta: "Identity Provider Issuer". Entra: "Microsoft Entra Identifier". Must match exactly.'),
        ui_field_label=_('Identity provider entity ID'),
    )
    IDP_SSO_URL = URLField(
        help_text=_('Single sign-on URL of the identity provider (HTTP-Redirect binding). Okta: "Identity Provider Single Sign-On URL". Entra: "Login URL".'),
        ui_field_label=_('Identity provider sign-on URL'),
    )
    IDP_CERT = SamlCertificateField(
        help_text=_('Signing certificate of the identity provider (PEM or the base64 text). Every response must be signed with its key.'),
        ui_field_label=_('Identity provider certificate'),
    )
    IDP_CERT_2 = SamlCertificateField(
        help_text=_('Optional second certificate, for the time the identity provider rolls its signing key over. Remove the old one afterwards.'),
        required=False,
        allow_null=True,
        allow_blank=True,
        ui_field_label=_('Identity provider certificate (next / previous)'),
    )
    SP_ENTITY_ID = CharField(
        help_text=_('Entity ID of Belfry as service provider (the audience of the assertion). Filled in with the ACS URL when left empty.'),
        required=False,
        allow_null=True,
        allow_blank=True,
        max_length=512,
        ui_field_label=_('Service provider entity ID'),
    )
    SP_PUBLIC_CERT = SamlCertificateField(
        help_text=_('Certificate of Belfry (PEM). Only needed to sign login requests or to receive encrypted assertions.'),
        required=False,
        allow_null=True,
        allow_blank=True,
        ui_field_label=_('Service provider certificate'),
    )
    SP_PRIVATE_KEY = PrivateKey(
        help_text=_('Private key (PEM, without passphrase) that belongs to the certificate. Stored encrypted and never shown again.'),
        required=False,
        allow_null=True,
        allow_blank=True,
        ui_field_label=_('Service provider private key'),
    )
    SIGN_REQUESTS = BooleanField(
        help_text=_('Sign the login requests (needs the service provider certificate and key). Entra and Okta do not require this.'),
        default=False,
        required=False,
        ui_field_label=_('Sign login requests'),
    )
    WANT_ENCRYPTED_ASSERTIONS = BooleanField(
        help_text=_(
            'Refuse assertions that are not encrypted (needs the service provider certificate and key, and encryption set up at the identity provider).'
        ),
        default=False,
        required=False,
        ui_field_label=_('Require encrypted assertions'),
    )
    UID_ATTRIBUTE = CharField(
        help_text=_(
            'Attribute that holds an immutable user id (never an email address or a name that can change). When empty, the NameID is the user id, '
            'and only a persistent NameID is accepted. Transient NameIDs are always refused.'
        ),
        required=False,
        allow_null=True,
        allow_blank=True,
        ui_field_label=_('User id attribute'),
    )
    ATTR_USERNAME = CharField(
        help_text=_('Attribute for the Belfry username of new users.'),
        required=False,
        allow_null=True,
        allow_blank=True,
        ui_field_label=_('Username attribute'),
    )
    ATTR_EMAIL = CharField(
        help_text=_('Attribute for the email address.'), required=False, allow_null=True, allow_blank=True, ui_field_label=_('Email attribute')
    )
    ATTR_FIRST_NAME = CharField(
        help_text=_('Attribute for the first name.'), required=False, allow_null=True, allow_blank=True, ui_field_label=_('First name attribute')
    )
    ATTR_LAST_NAME = CharField(
        help_text=_('Attribute for the last name.'), required=False, allow_null=True, allow_blank=True, ui_field_label=_('Last name attribute')
    )
    EMAIL_VERIFIED_BY_IDP = BooleanField(
        help_text=_(
            'Turn on only if the identity provider guarantees that email addresses are verified and cannot be chosen by users. '
            'Then "link to existing users" may also match on the email address (otherwise only on the username).'
        ),
        default=False,
        required=False,
        ui_field_label=_('Email addresses are verified by the identity provider'),
    )

    def validate(self, attrs):
        for name in ('IDP_SSO_URL', 'CALLBACK_URL'):
            if attrs.get(name):
                check_https(name, attrs[name])
        preset = attrs.get('PRESET') or 'custom'
        attrs['PRESET'] = preset
        for name, value in PRESETS[preset].items():
            if not attrs.get(name):
                attrs[name] = value
        for name in ('ATTR_USERNAME', 'ATTR_EMAIL', 'ATTR_FIRST_NAME', 'ATTR_LAST_NAME', 'UID_ATTRIBUTE', 'SP_ENTITY_ID'):
            if not attrs.get(name):
                attrs.pop(name, None)
        certificate, key = attrs.get('SP_PUBLIC_CERT'), attrs.get('SP_PRIVATE_KEY')
        if key and key != '$encrypted$' and not certificate:
            raise ValidationError({'SP_PUBLIC_CERT': _('The service provider certificate is required together with the private key.')})
        if certificate and not key:
            raise ValidationError({'SP_PRIVATE_KEY': _('The private key is required together with the service provider certificate.')})
        if certificate and key and key != '$encrypted$':
            try:
                matches = _saml.key_matches_certificate(key, certificate)
            except Exception:
                matches = False
            if not matches:
                raise ValidationError({'SP_PRIVATE_KEY': _('The private key does not belong to the service provider certificate.')})
        for flag in ('SIGN_REQUESTS', 'WANT_ENCRYPTED_ASSERTIONS'):
            if attrs.get(flag) and not (certificate and key):
                raise ValidationError({flag: _('This needs the service provider certificate and private key.')})
        return attrs


def cookie_name(slug):
    return COOKIE_PREFIX + re.sub(r'[^A-Za-z0-9_-]', '_', slug)[:60]


class SamlPlugin(ExternalLoginMixin, BaseAuth, AbstractAuthenticatorPlugin):
    configuration_class = SamlConfiguration
    configuration_encrypted_fields = ['SP_PRIVATE_KEY']
    EMAIL_TRUSTED = False

    # --- configuration -------------------------------------------------------------------------------------------

    @property
    def groups_claim(self):
        return self.setting('GROUPS_CLAIM') or PRESETS[self.setting('PRESET', 'custom')]['GROUPS_CLAIM']

    def acs_url(self):
        return self.callback_url()

    def sp_entity_id(self):
        stored = self.setting('SP_ENTITY_ID')
        # an entity id that was filled in from the callback URL (or from the placeholder address of a fresh install) is no choice of the
        # administrator: it follows the callback URL
        if stored and self.callback_is_automatic():
            if stored == self.setting('CALLBACK_URL') or (urlsplit(stored).hostname or '').lower() in PLACEHOLDER_HOSTS:
                stored = None
        return stored or self.acs_url()

    def saml_settings(self):
        return _saml.saml_settings_dict(
            acs_url=self.acs_url(),
            sp_entity_id=self.sp_entity_id(),
            idp_entity_id=self.setting('IDP_ENTITY_ID'),
            sso_url=self.setting('IDP_SSO_URL'),
            idp_certs=_saml.idp_certificates(self.database_instance.configuration),
            sp_cert=self.setting('SP_PUBLIC_CERT', ''),
            sp_key=self.setting('SP_PRIVATE_KEY', ''),
            sign_requests=bool(self.setting('SIGN_REQUESTS', False)),
            want_encrypted=bool(self.setting('WANT_ENCRYPTED_ASSERTIONS', False)),
            name_id_format=self.requested_name_id_format(),
        )

    def requested_name_id_format(self):
        """Without a user id attribute the NameID is the user id, and only a persistent one is accepted (get_user_id): ask for that format.

        An identity provider that does not force a format follows the request, and would otherwise answer with its own default.
        With a user id attribute the NameID is not used, so nothing is asked for. This only changes what is requested: the user id is
        still the NameID value, and a login that worked before was answered with a persistent NameID already."""
        return None if self.uid_attribute_name() else _saml.NAMEID_PERSISTENT

    def identity_issuer(self):
        return self.setting('IDP_ENTITY_ID')

    def email_trusted(self):
        return bool(self.setting('EMAIL_VERIFIED_BY_IDP', False)) and self.is_tenant_member()

    def can_link_existing(self):
        return self.is_tenant_member()

    def is_tenant_member(self):
        """False for Entra guest accounts (B2B): their address comes from another organization, it never finds a local account."""
        if self.setting('PRESET') != 'entra_id':
            return True
        attributes = getattr(self, '_login', None) and self._login.attributes or {}
        for name in ('http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name', self.setting('ATTR_USERNAME') or '', self.uid_attribute_name() or ''):
            for value in attributes.get(name, []):
                if '#ext#' in value.lower():
                    return False
        provider = attributes.get(ENTRA_IDENTITY_PROVIDER)
        if provider and not any(self.setting('IDP_ENTITY_ID', '').rstrip('/') == v.rstrip('/') for v in provider):
            return False
        return True

    def uid_attribute_name(self):
        return self.setting('UID_ATTRIBUTE')

    # --- starting the login --------------------------------------------------------------------------------------

    def saml_auth(self, post=None):
        self.ensure_callback_usable()
        try:
            return OneLogin_Saml2_Auth(_saml.request_data_for(self.acs_url(), post), old_settings=self.saml_settings())
        except OneLogin_Saml2_Error as exc:
            # the settings do not describe a working service provider: a configuration problem, not a server error
            logger.error(
                'SAML login method %s (id %s) has invalid settings (%s). Check TOWER_URL_BASE (Settings, System) and the login method.',
                self.database_instance.slug,
                self.database_instance.pk,
                str(exc)[:200],
            )
            raise errors.SiteUrlMisconfigured(self)

    def safe_next(self):
        target = self.strategy.session_get('next') or self.data.get('next') or ''
        if not isinstance(target, str) or not target.startswith('/') or target.startswith('//') or '\\' in target:
            return ''
        if not url_has_allowed_host_and_scheme(target, allowed_hosts=None):
            return ''
        return target[:2000]

    def auth_url(self):
        """URL of the identity provider with the AuthnRequest. Called twice per login by the library, so it is made once."""
        cached = getattr(self, '_auth_url', None)
        if cached:
            return cached
        auth = self.saml_auth()
        state = SamlLoginState.new_state()
        url = auth.login(return_to=state)
        binding = SamlLoginState.start(state, self.database_instance.slug, auth.get_last_request_id(), self.safe_next())
        request = self.strategy.request
        request._external_login_cookie = {
            'key': cookie_name(self.database_instance.slug),
            'value': binding,
            'max_age': COOKIE_MAX_AGE,
            'path': urlsplit(self.acs_url()).path,
            'secure': urlsplit(self.acs_url()).scheme == 'https',
            'httponly': True,
            # The response comes back as a cross-site POST; only SameSite=None cookies are sent with it. Without https the browser
            # would reject SameSite=None, which only happens for development setups where identity provider and Belfry share a site.
            'samesite': 'None' if urlsplit(self.acs_url()).scheme == 'https' else 'Lax',
        }
        self._auth_url = url
        return url

    # --- the callback --------------------------------------------------------------------------------------------

    def auth_complete(self, *args, **kwargs):
        request = self.strategy.request
        slug = self.database_instance.slug
        if not self.database_instance.enabled:
            raise errors.AuthenticatorDisabled(self)
        self.ensure_callback_usable()
        if request.method != 'POST':
            raise errors.InvalidLoginState(self)
        encoded = request.POST.get('SAMLResponse')
        state = request.POST.get('RelayState')
        row = SamlLoginState.consume(slug, state, request.COOKIES.get(cookie_name(slug)))
        if row is None:
            # also what an identity provider initiated login looks like: no RelayState of ours, no cookie
            logger.warning('SAML response without a login that this browser started (authenticator %s)', slug)
            raise errors.InvalidLoginState(self)
        login = _saml.validate_response(self, encoded_response=encoded, request_id=row.request_id, settings_dict=self.saml_settings())
        if not SamlSeenAssertion.use(slug, login.assertion_id, login.expires):
            raise errors.SamlResponseRejected(self, 'assertion was used before')
        self._login = login
        request._external_login_next = row.next_url
        request._external_login_clear_cookie = {'key': cookie_name(slug), 'path': urlsplit(self.acs_url()).path}

        response = {'attributes': login.attributes, 'name_id': login.name_id, 'name_id_format': login.name_id_format, 'session_index': login.session_index}
        groups = login.attributes.get(self.groups_claim)
        if groups is not None:
            response[self.groups_claim] = groups
        kwargs.update({'response': response, 'backend': self})
        with transaction.atomic():
            user = self.strategy.authenticate(*args, **kwargs)
            if not user:
                transaction.set_rollback(True)
        return user

    # --- identity ------------------------------------------------------------------------------------------------

    def get_user_id(self, details, response):
        attribute = self.uid_attribute_name()
        if attribute:
            values = [v for v in response['attributes'].get(attribute, []) if v and v.strip()]
            if len(values) != 1:
                raise errors.NoStableIdentifier(self)
            return values[0]
        value, fmt = response.get('name_id'), response.get('name_id_format')
        if not value or fmt != _saml.NAMEID_PERSISTENT:
            raise errors.NoStableIdentifier(self)
        return value

    def first_value(self, attributes, name):
        if not name:
            return None
        values = attributes.get(name) or []
        return values[0] if values else None

    def get_user_details(self, response):
        attributes = response['attributes']
        first = self.first_value(attributes, self.setting('ATTR_FIRST_NAME'))
        last = self.first_value(attributes, self.setting('ATTR_LAST_NAME'))
        return {
            'username': self.first_value(attributes, self.setting('ATTR_USERNAME')),
            'email': self.first_value(attributes, self.setting('ATTR_EMAIL')),
            'first_name': first,
            'last_name': last,
            'fullname': ' '.join(p for p in (first, last) if p) or None,
            'email_verified': True if self.email_trusted() else None,
        }

    def all_claims(self, response=None):
        return dict((response or {}).get('attributes') or {})

    def get_claims_attrs(self, response):
        return self.all_claims(response)

    def check_login_claims(self):
        attributes = self._login.attributes if getattr(self, '_login', None) else {}
        # Entra: more than 150 (SAML) groups are not sent, the response only points to the Graph API. "No groups" would
        # strip the roles of the user, so the login is refused.
        if any(name in attributes for name in _saml.GROUPS_OVERAGE_ATTRIBUTES):
            raise errors.GroupsOverage(self)

    def extra_data(self, user, uid, response, details, pipeline_kwargs):
        """Only non secret identity facts."""
        return {'iss': self.identity_issuer(), 'name_id_format': response.get('name_id_format')}


class AuthenticatorPlugin(SamlPlugin):
    type = 'saml'
    display_name = _('SAML')
    logger = logger

    def validate(self, serializer, data):
        """Create or change: slug and ACS URL, built from TOWER_URL_BASE, not from the request host.

        SP_ENTITY_ID is filled in with the ACS URL when empty and kept in step with it as long as it is that (see sp_entity_id)."""
        instance = serializer.instance
        previous = (instance.configuration if instance else None) or {}
        data = super().validate(serializer, data)
        configuration = data.get('configuration') if isinstance(data, dict) else None
        if configuration is not None and configuration.get('CALLBACK_URL_AUTOMATIC') and configuration.get('CALLBACK_URL'):
            entity_id = configuration.get('SP_ENTITY_ID')
            was_derived = not entity_id or (
                previous.get('CALLBACK_URL_AUTOMATIC') and entity_id == previous.get('SP_ENTITY_ID') == previous.get('CALLBACK_URL')
            )
            if was_derived:
                configuration['SP_ENTITY_ID'] = configuration['CALLBACK_URL']
        return data

    def add_related_fields(self, request, authenticator):
        return {'metadata': get_relative_url('authenticator-metadata', kwargs={'pk': authenticator.id})}


class SamlMetadataView(View):
    """SP metadata for the identity provider. Public by design: it only holds the entity id, the ACS URL and the public certificate."""

    def get(self, request, pk=None, format=None):
        authenticator = Authenticator.objects.filter(pk=pk, type=AuthenticatorPlugin.__module__).first()
        if authenticator is None:
            return HttpResponseNotFound()
        plugin = AuthenticatorPlugin(database_instance=authenticator)
        message = plugin.callback_is_automatic() and url_base_message()
        if message:
            logger.error('SP metadata of SAML login method %s (id %s) was asked for: %s', authenticator.slug, authenticator.pk, message)
            return HttpResponse(str(message), content_type='text/plain', status=409)
        settings_dict = plugin.saml_settings()
        settings_dict['sp'].pop('privateKey', None)
        try:
            saml_settings = OneLogin_Saml2_Settings(settings_dict, sp_validation_only=True)
            metadata = saml_settings.get_sp_metadata()
            if saml_settings.validate_metadata(metadata):
                raise ValueError('invalid metadata')
        except Exception:
            logger.exception('Could not build the SP metadata of authenticator %s', authenticator.pk)
            return HttpResponse('The metadata could not be created; check the configuration.', content_type='text/plain', status=409)
        response = HttpResponse(metadata, content_type='application/samlmetadata+xml')
        response['Content-Disposition'] = 'inline; filename="belfry-saml-metadata.xml"'
        return response


urls = [re_path(r'^authenticators/(?P<pk>[0-9]+)/metadata/$', SamlMetadataView.as_view(), name='authenticator-metadata')]

__all__ = ['AuthenticatorPlugin', 'urls', 'cookie_name']
