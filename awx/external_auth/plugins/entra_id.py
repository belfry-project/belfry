import logging
import re

from django.utils.translation import gettext_lazy as _
from rest_framework.serializers import ValidationError

from ansible_base.lib.serializers.fields import CharField, ChoiceField, ListField

from awx.external_auth import errors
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
