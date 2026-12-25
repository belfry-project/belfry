"""Login refusals with a stable machine readable code.

The code ends up in the error redirect (`/?auth_failed=<code>`), so the UI can show a text without parsing English.
Messages never contain claim values or secrets.
"""

from django.utils.translation import gettext_lazy as _
from social_core.exceptions import AuthException


SESSION_KEY = 'external_login_error'


class ExternalLoginError(AuthException):
    code = 'login_refused'
    default_message = _('Login was refused.')

    def __init__(self, backend=None, message=None):
        super().__init__(backend, str(message or self.default_message))
        self.message = str(message or self.default_message)
        # AnsibleBaseAuth swallows exceptions raised in the pipeline, so remember the reason in the session; the
        # login middleware puts it into the error redirect.
        strategy = getattr(backend, 'strategy', None)
        if strategy is not None:
            try:
                strategy.session_set(SESSION_KEY, self.code)
            except Exception:  # no session available (tests, shell)
                pass


class AuthenticatorDisabled(ExternalLoginError):
    code = 'authenticator_disabled'
    default_message = _('This login method is disabled.')


class InvalidIdentityToken(ExternalLoginError):
    code = 'invalid_token'
    default_message = _('The identity provider sent a token that could not be accepted.')


class WrongTenant(ExternalLoginError):
    code = 'wrong_tenant'
    default_message = _('The login does not belong to the configured tenant.')


class GroupsOverage(ExternalLoginError):
    code = 'groups_overage'
    default_message = _(
        'The user is a member of too many groups for the identity provider to include them in the token. '
        'Login is refused so that no roles are removed by mistake. Restrict the groups sent to this application in the identity provider.'
    )


class InactiveUser(ExternalLoginError):
    code = 'inactive_user'
    default_message = _('This account is disabled.')


class AccessDenied(ExternalLoginError):
    code = 'access_denied'
    default_message = _('Access was denied by the rules of this login method.')


class RolesNotApplied(ExternalLoginError):
    code = 'roles_failed'
    default_message = _('The rights of this user could not be updated, so the login was refused.')


class IdentityChanged(ExternalLoginError):
    code = 'identity_changed'
    default_message = _('The identity provider settings changed since this user last logged in; an administrator has to check the link.')


class ProviderUnavailable(ExternalLoginError):
    code = 'provider_unavailable'
    default_message = _('The identity provider could not be reached.')


class AccountConflict(ExternalLoginError):
    code = 'account_conflict'
    default_message = _('The account could not be created.')


class ProviderMisconfigured(ExternalLoginError):
    code = 'provider_misconfigured'
    default_message = _('The identity provider answered with data that does not match the configured issuer.')


class SiteUrlMisconfigured(ExternalLoginError):
    code = 'site_url_misconfigured'
    default_message = _(
        'The address of Belfry is not set up for logins. An administrator has to set TOWER_URL_BASE (Settings, System) to the https address of Belfry.'
    )


class FederatedTokenUnavailable(ExternalLoginError):
    code = 'federated_token_unavailable'
    default_message = _('This login method uses a federated credential, but the service account token file of Belfry could not be read.')


class InvalidLoginState(ExternalLoginError):
    """The callback does not belong to a login that this browser started (unsolicited, expired, repeated or foreign)."""

    code = 'invalid_state'
    default_message = _('The login session expired or does not belong to this browser. Start the login again.')


class SamlResponseRejected(InvalidIdentityToken):
    """A SAML response that failed validation. `reason` is for the log only; the redirect only carries the code."""

    def __init__(self, backend=None, reason='', message=None):
        super().__init__(backend, message)
        self.reason = reason


class NoStableIdentifier(ProviderMisconfigured):
    # A subclass of ProviderMisconfigured for code that catches that; its own code lets the UI say what to change.
    code = 'no_stable_identifier'
    default_message = _(
        'The identity provider did not send a stable user identifier: a persistent NameID, or the attribute configured as user id, is required.'
    )
