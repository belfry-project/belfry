"""OpenID Connect base for the okta, entra_id and oidc plugins.

Differences from the social-core / library implementation, on purpose:
 * the user id always comes from the validated ID token, never from the userinfo response
 * discovery and the key set are fetched per login and never cached across authenticators (social-core caches per class)
 * issuer and audience are fixed by the configuration; tokens are verified with asymmetric algorithms only
 * PKCE and the state parameter are always used
 * tokens are not stored with the user link
"""

import logging

import jwt
from django.utils.translation import gettext_lazy as _
from rest_framework.serializers import ValidationError
from social_core.backends.open_id_connect import OpenIdConnectAuth
from social_core.exceptions import AuthMissingParameter, AuthTokenError

from ansible_base.authentication.authenticator_plugins.base import AbstractAuthenticatorPlugin
from ansible_base.lib.serializers.fields import CharField, ListField
from ansible_base.lib.serializers.validators import JWTAlgorithmListFieldValidator, asymmetric_jwt_algorithms

from awx.external_auth import errors
from awx.external_auth.plugins._common import ExternalLoginConfiguration, ExternalLoginMixin, callback_url_for, check_https

logger = logging.getLogger('awx.external_auth.oidc')


class OIDCConfiguration(ExternalLoginConfiguration):
    documentation_url = 'https://docs.ansible.com/'  # replaced by the docs part of the project

    KEY = CharField(
        help_text=_('Client ID of the application registered at the identity provider. Also the expected audience of the ID token.'),
        ui_field_label=_('Client ID'),
    )
    SECRET = CharField(help_text=_('Client secret of the application. Stored encrypted and never shown again.'), ui_field_label=_('Client secret'))
    SCOPE = ListField(
        child=CharField(),
        help_text=_('Scopes to request. `openid` is always requested.'),
        required=False,
        default=['openid', 'profile', 'email'],
        ui_field_label=_('Scopes'),
    )
    USERNAME_KEY = CharField(
        help_text=_('Claim used as the Belfry username of new users.'),
        required=False,
        default='preferred_username',
        ui_field_label=_('Username claim'),
    )
    JWT_ALGORITHMS = ListField(
        child=CharField(),
        help_text=_('Signature algorithms accepted for the ID token (asymmetric only).'),
        required=False,
        default=['RS256'],
        validators=[JWTAlgorithmListFieldValidator(asymmetric_jwt_algorithms)],
        ui_field_label=_('Accepted signature algorithms'),
    )

    def validate(self, attrs):
        # Called for the whole configuration; scheme checks need the setting, so they live here and not on the fields.
        for name in ('ISSUER', 'CALLBACK_URL'):
            if attrs.get(name):
                check_https(name, attrs[name])
        scope = list(attrs.get('SCOPE') or [])
        if 'openid' not in scope:
            scope.insert(0, 'openid')
        attrs['SCOPE'] = scope
        if not attrs.get('GROUPS_CLAIM'):
            attrs['GROUPS_CLAIM'] = self.DEFAULT_GROUPS_CLAIM
        return attrs

    DEFAULT_GROUPS_CLAIM = 'groups'


class OIDCLoginPlugin(ExternalLoginMixin, OpenIdConnectAuth, AbstractAuthenticatorPlugin):
    """Base class; concrete plugins live in okta.py, entra_id.py and oidc.py."""

    configuration_class = OIDCConfiguration
    configuration_encrypted_fields = ['SECRET']
    DEFAULT_USE_PKCE = True
    STATE_PARAMETER = True
    REDIRECT_STATE = False
    VALIDATE_AT_HASH = True
    JWT_DECODE_OPTIONS = {'verify_signature': True, 'verify_exp': True, 'verify_aud': True, 'verify_iss': True, 'require': ['exp', 'iat', 'iss', 'aud', 'sub']}
    DEFAULT_SCOPE = ['openid', 'profile', 'email']
    ID_TOKEN_MAX_AGE = 600
    USERINFO = True  # call the userinfo endpoint and merge it (the ID token still decides the identity)

    # --- configuration -------------------------------------------------------------------------------------------

    def setting(self, name, default=None):
        """Security relevant values are fixed in the class and cannot be changed through the stored configuration."""
        if name in ('JWT_DECODE_OPTIONS', 'VALIDATE_AT_HASH', 'ID_TOKEN_MAX_AGE', 'SANITIZE_REDIRECTS', 'VERIFY_SSL', 'ID_KEY', 'ID_TOKEN_ISSUER'):
            return getattr(self, name, default)
        return super().setting(name, default)

    def issuer(self):
        raise NotImplementedError

    def oidc_endpoint(self):
        # The issuer is kept exactly as entered (the iss claim and the discovery document must equal it, also when it ends in a slash);
        # only the discovery URL is built without the trailing slash.
        return self.issuer().rstrip('/')

    def identity_issuer(self):
        return self.issuer()

    def id_token_issuer(self):
        return self.issuer()

    def get_redirect_uri(self, state=None):
        slug = self.database_instance.slug
        return self.setting('CALLBACK_URL') or callback_url_for(slug)

    # --- network -------------------------------------------------------------------------------------------------

    def oidc_config(self):
        """Discovery document, fetched fresh, and refused if it does not belong to the configured issuer."""
        config = getattr(self, '_discovery', None)
        if config is None:
            config = self.get_json(f'{self.oidc_endpoint()}/.well-known/openid-configuration')
            if not isinstance(config, dict) or config.get('issuer') != self.issuer():
                raise errors.ProviderMisconfigured(self)
            for key in ('authorization_endpoint', 'token_endpoint', 'jwks_uri'):
                try:
                    check_https(key, config.get(key))
                except ValidationError:  # a login problem of the provider, not a server error
                    raise errors.ProviderMisconfigured(self)
            self._discovery = config
        return config

    def get_jwks_keys(self):
        response = self.request(self.jwks_uri())
        keys = response.json().get('keys')
        if not isinstance(keys, list):
            raise AuthTokenError(self, 'No signing keys')
        return keys

    def find_valid_key(self, id_token):
        header = jwt.get_unverified_header(id_token)
        allowed = self.setting('JWT_ALGORITHMS', ['RS256'])
        if header.get('alg') not in allowed:
            raise AuthTokenError(self, 'Signature algorithm not accepted')
        kid = header.get('kid')
        message, encoded_sig = id_token.rsplit('.', 1)
        signature = jwt.utils.base64url_decode(encoded_sig.encode('utf-8'))
        for key in self.get_jwks_keys():
            if kid is not None and kid != key.get('kid'):
                continue
            key = dict(key)
            key.setdefault('alg', header['alg'])
            if key['alg'] != header['alg']:
                continue
            try:
                jwk = jwt.PyJWK(key)
                if jwk.Algorithm.verify(message.encode('utf-8'), jwk.key, signature):
                    return key
            except jwt.PyJWTError:
                continue
        return None

    def user_data(self, access_token, *args, **kwargs):
        if not self.USERINFO:
            return {}
        try:
            userinfo_url = self.userinfo_url()
        except AuthMissingParameter:
            return {}
        info = self.get_json(userinfo_url, headers={'Authorization': f'Bearer {access_token}'})
        if not isinstance(info, dict):
            return {}
        return self.validate_userinfo_sub(info) or {}

    # --- identity ------------------------------------------------------------------------------------------------

    ID_CLAIM = 'sub'

    def get_user_id(self, details, response):
        if self.id_token is None:
            raise AuthTokenError(self, 'No ID token')
        value = self.id_token.get(self.ID_CLAIM)
        if not isinstance(value, str) or not value:
            raise AuthTokenError(self, 'The ID token has no user id')
        return value

    def get_user_details(self, response):
        details = super().get_user_details(response)
        for key in ('username', 'email', 'first_name', 'last_name', 'fullname'):
            if not isinstance(details.get(key), str):
                details[key] = None
        verified = self.id_token.get('email_verified') if self.id_token else None
        if isinstance(response, dict) and 'email_verified' in response:
            verified = response['email_verified']
        if isinstance(verified, str):
            verified = verified.lower() == 'true'
        details['email_verified'] = verified if isinstance(verified, bool) else None
        if not details.get('first_name') and not details.get('last_name') and details.get('fullname'):
            first, _sep, last = details['fullname'].partition(' ')
            details['first_name'], details['last_name'] = first, last
        return details

    def all_claims(self, response=None):
        """ID token claims with the userinfo response on top; token strings are left out."""
        claims = dict(self.id_token or {})
        for key, value in (response or {}).items():
            if key not in ('access_token', 'refresh_token', 'id_token', 'token_type', 'expires_in', 'scope'):
                claims[key] = value
        return claims

    def get_claims_attrs(self, response):
        return self.all_claims(response)

    def extra_data(self, user, uid, response, details, pipeline_kwargs):
        """Only non secret identity facts; no access, refresh or ID token."""
        return {'iss': self.identity_issuer(), **self.extra_identity()}

    def extra_identity(self):
        return {}

    # --- login hooks ---------------------------------------------------------------------------------------------

    def check_login_claims(self):
        claims = self.id_token or {}
        if claims.get('iss') != self.id_token_issuer():
            raise errors.InvalidIdentityToken(self)
