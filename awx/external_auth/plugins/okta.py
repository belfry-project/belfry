import logging

from django.utils.translation import gettext_lazy as _

from ansible_base.lib.serializers.fields import CharField, ListField, URLField

from awx.external_auth.plugins._oidc import OIDCConfiguration, OIDCLoginPlugin

logger = logging.getLogger('awx.external_auth.okta')


class OktaConfiguration(OIDCConfiguration):
    documentation_url = 'https://developer.okta.com/docs/guides/implement-grant-type/authcode/main/'

    ISSUER = URLField(
        help_text=_(
            'Issuer URL of the Okta authorization server, for example https://example.okta.com (org authorization server) or '
            'https://example.okta.com/oauth2/default (custom authorization server). Must be exactly the `iss` of the tokens.'
        ),
        ui_field_label=_('Okta issuer URL'),
    )
    SCOPE = ListField(
        child=CharField(),
        help_text=_('Scopes to request. Add `groups` to receive the groups of the user.'),
        required=False,
        default=['openid', 'profile', 'email', 'groups'],
        ui_field_label=_('Scopes'),
    )


class AuthenticatorPlugin(OIDCLoginPlugin):
    configuration_class = OktaConfiguration
    type = 'okta'
    display_name = _('Okta')
    logger = logger
    # Okta users are managed by the organisation; email is only usable for linking when Okta says it is verified, which
    # the default rule (email_verified) already covers.
    EMAIL_TRUSTED = False
    DEFAULT_GROUPS_CLAIM = 'groups'
    DEFAULT_SCOPE = ['openid', 'profile', 'email', 'groups']

    def issuer(self):
        return self.setting('ISSUER')
