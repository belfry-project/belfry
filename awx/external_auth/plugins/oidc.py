import logging

from django.utils.translation import gettext_lazy as _

from ansible_base.lib.serializers.fields import URLField

from awx.external_auth.plugins._oidc import OIDCConfiguration, OIDCLoginPlugin

logger = logging.getLogger('awx.external_auth.oidc')


class GenericOIDCConfiguration(OIDCConfiguration):
    documentation_url = 'https://openid.net/specs/openid-connect-core-1_0.html'

    ISSUER = URLField(
        help_text=_(
            'Issuer URL of the identity provider. Belfry reads `<issuer>/.well-known/openid-configuration` and requires that its `issuer` '
            'is exactly this value.'
        ),
        ui_field_label=_('Issuer URL'),
    )


class AuthenticatorPlugin(OIDCLoginPlugin):
    configuration_class = GenericOIDCConfiguration
    type = 'oidc'
    display_name = _('OpenID Connect (generic)')
    logger = logger
    EMAIL_TRUSTED = False  # needs email_verified = true to match an existing user by email
    DEFAULT_GROUPS_CLAIM = 'groups'

    def issuer(self):
        return self.setting('ISSUER')
