"""Parts shared by all external login plugins (OIDC now, SAML later). Modules starting with `_` are not loaded as plugins."""

import logging
from urllib.parse import urljoin, urlsplit

from django.conf import settings
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from rest_framework.serializers import ValidationError

from ansible_base.authentication.authenticator_plugins.base import AbstractAuthenticatorPlugin, BaseAuthenticatorConfiguration
from ansible_base.authentication.authenticator_plugins.utils import generate_authenticator_slug
from ansible_base.authentication.social_auth import SocialAuthMixin
from ansible_base.lib.serializers.fields import BooleanField, CharField, URLField

from awx.external_auth import errors
from awx.main.utils.encryption import is_reserved_secret, reserved_secret_message

logger = logging.getLogger('awx.external_auth.plugins')

# The value TOWER_URL_BASE has on a fresh install. Nobody can log in to that address.
PLACEHOLDER_HOSTS = ('platformhost',)


def allow_insecure_http():
    return bool(getattr(settings, 'EXTERNAL_AUTH_ALLOW_INSECURE_HTTP', False))


def check_https(name, value):
    """Only https URLs, except when the (development only) setting EXTERNAL_AUTH_ALLOW_INSECURE_HTTP is on."""
    if not value:
        return value
    scheme = urlsplit(value).scheme
    if scheme != 'https' and not (scheme == 'http' and allow_insecure_http()):
        raise ValidationError({name: _('This URL must start with https://.')})
    return value


def callback_url_for(slug):
    """The URL the identity provider sends the user back to, built from TOWER_URL_BASE so it is https behind a proxy."""
    base = str(getattr(settings, 'TOWER_URL_BASE', '') or '').rstrip('/') + '/'
    return urljoin(base, reverse('social:complete', kwargs={'backend': slug}).lstrip('/'))


def url_base_problem():
    """Why TOWER_URL_BASE can not be used to build the callback URL of a login method, or None when it can."""
    base = str(getattr(settings, 'TOWER_URL_BASE', '') or '').strip()
    if not base:
        return _('TOWER_URL_BASE is empty.')
    parts = urlsplit(base)
    if not parts.hostname:
        return _('TOWER_URL_BASE has no valid host name.')
    if parts.hostname.lower() in PLACEHOLDER_HOSTS:
        return _('TOWER_URL_BASE still has its placeholder value.')
    if parts.scheme != 'https' and not (parts.scheme == 'http' and allow_insecure_http()):
        return _('TOWER_URL_BASE must start with https://.')
    return None


def url_base_message():
    problem = url_base_problem()
    return (
        _('%(problem)s Set TOWER_URL_BASE (Settings, System) to the https address people use to reach Belfry, or enter the Callback URL yourself.')
        % {'problem': problem}
        if problem
        else None
    )


class ExternalLoginConfiguration(BaseAuthenticatorConfiguration):
    # Raw pass-through settings would allow switching off token checks, so this schema does not offer them.
    ADDITIONAL_UNVERIFIED_ARGS = None

    CALLBACK_URL = URLField(
        help_text=_('Enter this URL as the redirect (reply) URL in the identity provider. Filled in automatically from the Belfry URL when left empty.'),
        required=False,
        allow_null=True,
        ui_field_label=_('Callback URL'),
    )
    CALLBACK_URL_AUTOMATIC = BooleanField(
        help_text=_(
            'On: the callback URL is built from TOWER_URL_BASE and follows it when it changes. Off: the callback URL you entered is used as it is. '
            'Set by Belfry: it is on when the callback URL is left empty.'
        ),
        required=False,
        allow_null=True,
        ui_field_label=_('Callback URL follows the Belfry URL'),
    )
    LINK_EXISTING_USERS = BooleanField(
        help_text=_(
            'Off (recommended): the first login always creates a new user. On: a first login may take over ONE existing user with the same '
            'username or email, but only if that user has no password, is not a superuser or system auditor and is not linked to another login method. '
            'Meant for sites that migrate users created by an earlier single sign-on setup. DANGER: do not turn this on for an identity provider '
            'where people can register themselves or choose their own username or email address; anyone could then take over a matching account.'
        ),
        default=False,
        required=False,
        ui_field_label=_('Link to existing users without a password'),
    )
    GROUPS_CLAIM = CharField(
        help_text=_('Name of the claim that holds the user groups, used by authenticator maps with a group trigger.'),
        required=False,
        allow_null=True,
        ui_field_label=_('Groups claim'),
    )


class ExternalLoginMixin(SocialAuthMixin):
    """Behaviour every external login plugin has in common, independent of the protocol."""

    category = 'sso'
    # Is the email address of this provider controlled by the organisation (tenant admins) so that it may be used to find
    # an existing user when LINK_EXISTING_USERS is on? If False, the provider must say email_verified = true.
    EMAIL_TRUSTED = False

    def setting(self, name, default=None):
        """A secret that could not be decrypted is never returned, not even as an empty value: the login is refused."""
        from awx.external_auth.backend import unreadable_secrets

        if name in unreadable_secrets(self.database_instance):
            logger.error(
                'Login refused: setting %s of login method %s (id %s) can not be decrypted', name, self.database_instance.name, self.database_instance.pk
            )
            raise errors.ProviderMisconfigured(self)
        return super().setting(name, default)

    def email_trusted(self):
        """May the email of THIS login be used to find an existing user? Evaluated after the token was validated."""
        return self.EMAIL_TRUSTED

    def can_link_existing(self):
        """May this login take over an existing user at all (when LINK_EXISTING_USERS is on)? Plugins refuse for guest accounts."""
        return True

    def check_login_claims(self):
        """Raise ExternalLoginError for a login that must be refused although the token itself is valid."""

    def identity_issuer(self):
        """Stable name of the identity source (issuer, entity id). Stored with the link; a change blocks logins."""
        return None

    # --- the callback URL ----------------------------------------------------------------------------------------

    def callback_is_automatic(self):
        """Built from TOWER_URL_BASE (and following it) or entered by the administrator?"""
        automatic = self.setting('CALLBACK_URL_AUTOMATIC', None)
        if automatic is not None:
            return bool(automatic)
        stored = self.setting('CALLBACK_URL', None)
        # login methods made before the flag existed: the callback stored at that time is only an explicit choice when it is a real address
        return not stored or (urlsplit(stored).hostname or '').lower() in PLACEHOLDER_HOSTS

    def callback_url(self):
        if self.callback_is_automatic():
            return callback_url_for(self.database_instance.slug)
        return self.setting('CALLBACK_URL')

    def ensure_callback_usable(self):
        """Refuse to start a login that can not work because of the site address: a login problem (redirect), never a server error."""
        if not self.callback_is_automatic():
            return
        problem = url_base_problem()
        if problem:
            logger.error(
                'Login method %s (id %s) can not be used: %s Set TOWER_URL_BASE (Settings, System) or give the login method a Callback URL.',
                self.database_instance.slug,
                self.database_instance.pk,
                problem,
            )
            raise errors.SiteUrlMisconfigured(self)

    def validate(self, serializer, data):
        """Create or change: slug and callback URL. The callback is built from TOWER_URL_BASE, not from the request host, and follows it."""
        instance = serializer.instance
        if instance and 'configuration' not in data:
            if data.get('enabled') and not instance.enabled:
                self.check_can_enable(instance)
            return data
        configuration = data['configuration']
        previous_configuration = (instance.configuration if instance else None) or {}
        refused = {
            name: [reserved_secret_message(name)]
            for name in self.configuration_encrypted_fields
            if is_reserved_secret(configuration.get(name)) and configuration.get(name) != previous_configuration.get(name)
        }
        if refused:
            raise ValidationError({'configuration': refused})
        if instance:
            slug = instance.slug
        else:
            data['slug'] = generate_authenticator_slug(data.get('slug'))
            slug = data['slug']
        previous = (instance.configuration if instance else None) or {}
        given = configuration.get('CALLBACK_URL')
        automatic = configuration.get('CALLBACK_URL_AUTOMATIC')
        if automatic is None:
            # not said: empty means automatic; a form that sends back the value it got keeps it automatic
            automatic = not given or (bool(previous.get('CALLBACK_URL_AUTOMATIC')) and given == previous.get('CALLBACK_URL'))
        if automatic:
            enabled = data.get('enabled', instance.enabled if instance else False)
            message = url_base_message()
            if message and (enabled or not instance):
                raise ValidationError({'configuration': {'CALLBACK_URL': [message]}})
            if message:
                # an existing, disabled login method may still be edited before the address is known: nothing is stored for the callback
                configuration.pop('CALLBACK_URL', None)
            else:
                configuration['CALLBACK_URL'] = callback_url_for(slug)
        else:
            check_https('CALLBACK_URL', given)
        configuration['CALLBACK_URL_AUTOMATIC'] = bool(automatic)
        return data

    def check_can_enable(self, instance):
        plugin = type(self)(database_instance=instance)
        if plugin.callback_is_automatic() and url_base_message():
            raise ValidationError({'detail': url_base_message()})

    def get_user_groups(self, extra_groups=None):
        return extra_groups or []

    @property
    def groups_claim(self):
        return self.setting('GROUPS_CLAIM') or self.DEFAULT_GROUPS_CLAIM

    DEFAULT_GROUPS_CLAIM = 'groups'


__all__ = ['AbstractAuthenticatorPlugin', 'ExternalLoginConfiguration', 'ExternalLoginMixin', 'callback_url_for', 'check_https']
