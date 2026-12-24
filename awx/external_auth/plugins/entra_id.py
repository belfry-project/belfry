import logging
import re

import requests
from django.utils.translation import gettext_lazy as _
from rest_framework.serializers import ValidationError
from social_core.exceptions import AuthConnectionError
from social_core.utils import user_agent

from ansible_base.lib.serializers.fields import CharField, ChoiceField, ListField

from awx.external_auth import errors
from awx.external_auth.plugins import _federated
from awx.external_auth.plugins._federated import CREDENTIAL_CLIENT_SECRET, CREDENTIAL_FEDERATED
from awx.external_auth.plugins._oidc import OIDCConfiguration, OIDCLoginPlugin

logger = logging.getLogger('awx.external_auth.entra_id')

AUTHORITIES = {
    'public': 'https://login.microsoftonline.com',
    'us_government': 'https://login.microsoftonline.us',
    'china': 'https://login.partner.microsoftonline.cn',
}
GUID = re.compile(r'^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$')


class EntraIDConfiguration(OIDCConfiguration):
    documentation_url = 'https://learn.microsoft.com/entra/identity-platform/v2-protocols-oidc'

    TENANT_ID = CharField(
        help_text=_('Directory (tenant) ID of your Microsoft Entra ID tenant, a GUID. Only users of this tenant can log in.'),
        ui_field_label=_('Tenant ID'),
    )
    CLOUD = ChoiceField(
        help_text=_('Microsoft cloud the tenant lives in.'),
        choices=list(AUTHORITIES),
        default='public',
        required=False,
        ui_field_label=_('Cloud'),
    )
    CREDENTIAL_TYPE = ChoiceField(
        help_text=_(
            'How Belfry proves its identity to Microsoft Entra ID at the token endpoint. `client_secret`: with the client secret below. '
            '`federated`: with the projected Kubernetes service account token of the web pod (workload identity federation); then no '
            'client secret exists, is sent or is stored. The token file path is a server setting and cannot be changed here.'
        ),
        choices=[CREDENTIAL_CLIENT_SECRET, CREDENTIAL_FEDERATED],
        default=CREDENTIAL_CLIENT_SECRET,
        required=False,
        ui_field_label=_('Credential type'),
    )
    SECRET = CharField(
        help_text=_(
            'Client secret of the application. Required for credential type `client_secret`; must be empty for `federated`. Stored encrypted and never shown again.'
        ),
        required=False,
        allow_null=True,
        allow_blank=True,
        ui_field_label=_('Client secret'),
    )
    SCOPE = ListField(
        child=CharField(),
        help_text=_('Scopes to request. The groups claim is configured on the application registration, not by scope.'),
        required=False,
        default=['openid', 'profile', 'email'],
        ui_field_label=_('Scopes'),
    )

    def validate(self, attrs):
        if not GUID.match(attrs.get('TENANT_ID', '')):
            raise ValidationError({'TENANT_ID': _('The tenant ID must be a GUID such as 11111111-2222-3333-4444-555555555555.')})
        attrs['TENANT_ID'] = attrs['TENANT_ID'].lower()
        attrs.setdefault('CLOUD', 'public')
        credential = attrs.setdefault('CREDENTIAL_TYPE', CREDENTIAL_CLIENT_SECRET)
        secret = attrs.get('SECRET')
        if credential == CREDENTIAL_FEDERATED:
            if secret:
                raise ValidationError(
                    {
                        'SECRET': _(
                            'A client secret cannot be combined with credential type "federated". Leave SECRET empty (null) or switch the credential type to "client_secret".'
                        )
                    }
                )
            attrs.pop('SECRET', None)  # nothing is stored, also not an empty value
        elif not secret:
            raise ValidationError(
                {'SECRET': _('The client secret is required for credential type "client_secret". Set it, or use credential type "federated".')}
            )
        return super().validate(attrs)


class AuthenticatorPlugin(OIDCLoginPlugin):
    """Microsoft Entra ID with the v2.0 endpoints of one tenant.

    Not the library `azuread` plugin, which uses the `common` endpoint, protocol v1, `upn` as user id and the full name as username.
    The user id is the `oid` claim, the tenant is checked through the issuer and the `tid` claim.
    """

    configuration_class = EntraIDConfiguration
    type = 'entra_id'
    display_name = _('Microsoft Entra ID')
    logger = logger
    ID_CLAIM = 'oid'
    USERINFO = False  # the ID token has everything needed; the Graph userinfo endpoint lacks preferred_username and groups
    DEFAULT_GROUPS_CLAIM = 'groups'

    def is_tenant_member(self):
        """False for guest accounts (B2B): their email comes from another organization and must never find a local account."""
        claims = self.id_token or {}
        preferred = claims.get('preferred_username')
        if isinstance(preferred, str) and '#ext#' in preferred.lower():
            return False
        idp = claims.get('idp')
        if idp is not None and self.tenant() not in str(idp).lower():
            return False
        acct = claims.get('acct')
        if acct is not None and str(acct) != '0':
            return False
        return True

    def can_link_existing(self):
        return self.is_tenant_member()

    def email_trusted(self):
        return self.is_tenant_member()  # members: the email comes from the tenant directory

    def tenant(self):
        return str(self.setting('TENANT_ID')).lower()

    # --- how Belfry identifies itself at the token endpoint ----------------------------------------------------------

    def federated(self):
        credential = self.setting('CREDENTIAL_TYPE') or CREDENTIAL_CLIENT_SECRET
        if credential not in (CREDENTIAL_CLIENT_SECRET, CREDENTIAL_FEDERATED):
            logger.error('Login refused: unknown credential type for authenticator %s', self.database_instance.slug)
            raise errors.ProviderMisconfigured(self)
        return credential == CREDENTIAL_FEDERATED

    def authority(self):
        return AUTHORITIES[self.setting('CLOUD') or 'public']

    def use_basic_auth(self):
        return False if self.federated() else super().use_basic_auth()

    def auth_complete_credentials(self):
        return None if self.federated() else super().auth_complete_credentials()

    def auth_complete_params(self, state=None):
        if not self.federated():
            if not self.setting('SECRET'):
                # never fall back to the federated credential
                logger.error('Login refused: authenticator %s uses a client secret but has none', self.database_instance.slug)
                raise errors.ProviderMisconfigured(self)
            return super().auth_complete_params(state)
        # Check the destination first so the token file is not even read for a wrong endpoint
        _federated.check_destination(self, self.access_token_url(), self.authority(), self.tenant())
        params = super().auth_complete_params(state)
        params.pop('client_secret', None)  # never send a secret in this mode, also not one left over in the stored data
        params['client_assertion_type'] = _federated.CLIENT_ASSERTION_TYPE
        params['client_assertion'] = _federated.read_assertion(self)
        return params

    def request(self, url, *, method='GET', headers=None, data=None, json=None, auth=None, params=None, timeout=None):
        if not (data and 'client_assertion' in data):
            return super().request(url, method=method, headers=headers, data=data, json=json, auth=auth, params=params, timeout=timeout)
        # The request with the assertion. Last check before sending; no redirects (a redirect would forward the assertion).
        _federated.check_destination(self, url, self.authority(), self.tenant())
        if not self.federated() or 'client_secret' in data or auth is not None or json is not None or params is not None:
            raise errors.ProviderMisconfigured(self)
        headers = dict(headers or {})
        headers.setdefault('User-Agent', self.setting('USER_AGENT') or user_agent())
        try:
            response = requests.request(
                method,
                url,
                headers=headers,
                data=data,
                timeout=timeout or self.setting('REQUESTS_TIMEOUT') or 5.0,
                proxies=self.setting('PROXIES'),
                verify=self.setting('VERIFY_SSL', True),
                allow_redirects=False,
            )
        except requests.ConnectionError as err:
            raise AuthConnectionError(self, str(err)) from err
        if 300 <= response.status_code < 400:
            logger.error('Federated login refused: the token endpoint answered with a redirect')
            raise errors.ProviderMisconfigured(self)
        response.raise_for_status()
        return response

    def issuer(self):
        return f"{AUTHORITIES[self.setting('CLOUD') or 'public']}/{self.tenant()}/v2.0"

    def extra_identity(self):
        return {'tid': self.tenant()}

    def check_login_claims(self):
        super().check_login_claims()
        claims = self.id_token or {}
        if str(claims.get('tid', '')).lower() != self.tenant():
            raise errors.WrongTenant(self)
        if claims.get('ver') not in (None, '2.0'):
            raise errors.InvalidIdentityToken(self)
        # More than 200 groups (150 in some token types) are not sent; the token only points to the Graph API instead.
        # Treating that as "no groups" would silently remove the roles of the user, so the login is refused.
        names = claims.get('_claim_names')
        if 'hasgroups' in claims or (isinstance(names, dict) and 'groups' in names) or (names and not isinstance(names, dict)):
            raise errors.GroupsOverage(self)
