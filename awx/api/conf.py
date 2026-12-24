# Django
from django.utils.translation import gettext_lazy as _

# Django REST Framework
from rest_framework import serializers

# AWX
from awx.conf import fields, register, register_validate

register(
    'SESSION_COOKIE_AGE',
    field_class=fields.IntegerField,
    min_value=60,
    max_value=30000000000,  # approx 1,000 years, higher values give OverflowError
    label=_('Idle Time Force Log Out'),
    help_text=_('Number of seconds that a user is inactive before they will need to login again.'),
    category=_('Authentication'),
    category_slug='authentication',
    unit=_('seconds'),
)
register(
    'SESSIONS_PER_USER',
    field_class=fields.IntegerField,
    min_value=-1,
    label=_('Maximum number of simultaneous logged in sessions'),
    help_text=_('Maximum number of simultaneous logged in sessions a user may have. To disable enter -1.'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'DISABLE_LOCAL_AUTH',
    field_class=fields.BooleanField,
    label=_('Disable the built-in authentication system'),
    help_text=_("Controls whether users are prevented from using the built-in authentication system. "),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'AUTH_BASIC_ENABLED',
    field_class=fields.BooleanField,
    label=_('Enable HTTP Basic Auth'),
    help_text=_('Enable HTTP Basic Auth for the API Browser.'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'API_TOKEN_EXPIRE_SECONDS',
    field_class=fields.IntegerField,
    min_value=60,
    max_value=315360000,  # 10 years
    label=_('API token lifetime'),
    help_text=_(
        'How long a new API token stays valid, in seconds. The default is one year (31536000). '
        'This only applies to tokens created after the change: existing tokens keep the expiry they were created with. '
        'Expired tokens are refused and removed automatically.'
    ),
    category=_('Authentication'),
    category_slug='authentication',
    unit=_('seconds'),
)
register(
    'ALLOW_OAUTH2_FOR_EXTERNAL_USERS',
    field_class=fields.BooleanField,
    default=False,
    label=_('Allow API tokens for users of external login providers'),
    help_text=_(
        'If off (the default), users who sign in through an external identity provider (for example Okta or Microsoft Entra ID) '
        'can not create API tokens, and their existing tokens are refused. '
        'Turn this on only if you accept that a token keeps working after the person was disabled or removed at the identity provider. '
        'For automation use a local service account with its own token instead.'
    ),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'LOGIN_REDIRECT_OVERRIDE',
    field_class=fields.CharField,
    allow_blank=True,
    required=False,
    default='',
    label=_('Login redirect override URL'),
    help_text=_('URL to which unauthorized users will be redirected to log in.  If blank, users will be sent to the login page.'),
    warning_text=_('Changing the redirect URL could impact the ability to login if local authentication is also disabled.'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'ALLOW_METRICS_FOR_ANONYMOUS_USERS',
    field_class=fields.BooleanField,
    default=False,
    label=_('Allow anonymous users to poll metrics'),
    help_text=_('If true, anonymous users are allowed to poll metrics.'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'LOCAL_PASSWORD_MIN_LENGTH',
    field_class=fields.IntegerField,
    min_value=0,
    default=0,
    label=_('Minimum number of characters in local password'),
    help_text=_('Minimum number of characters required in a local password. 0 means no minimum'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'LOCAL_PASSWORD_MIN_DIGITS',
    field_class=fields.IntegerField,
    min_value=0,
    default=0,
    label=_('Minimum number of digit characters in local password'),
    help_text=_('Minimum number of digit characters required in a local password. 0 means no minimum'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'LOCAL_PASSWORD_MIN_UPPER',
    field_class=fields.IntegerField,
    min_value=0,
    default=0,
    label=_('Minimum number of uppercase characters in local password'),
    help_text=_('Minimum number of uppercase characters required in a local password. 0 means no minimum'),
    category=_('Authentication'),
    category_slug='authentication',
)
register(
    'LOCAL_PASSWORD_MIN_SPECIAL',
    field_class=fields.IntegerField,
    min_value=0,
    default=0,
    label=_('Minimum number of special characters in local password'),
    help_text=_('Minimum number of special characters required in a local password. 0 means no minimum'),
    category=_('Authentication'),
    category_slug='authentication',
)


def external_login_enabled():
    """True if people can log in through at least one external login method (OIDC, Okta, Microsoft Entra ID, SAML)."""
    from ansible_base.authentication.models import Authenticator  # models are not loaded yet when this module is imported

    return Authenticator.objects.filter(enabled=True, type__startswith='awx.external_auth.plugins.').exists()


def authentication_validate(serializer, attrs):
    if attrs.get('DISABLE_LOCAL_AUTH', False) and not external_login_enabled():
        raise serializers.ValidationError(_("There are no remote authentication systems configured."))
    return attrs


register_validate('authentication', authentication_validate)
