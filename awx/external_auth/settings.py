"""Settings that must be applied after the django-ansible-base settings factory has run.

The factory overwrites SOCIAL_AUTH_PIPELINE and adds its own middleware and REST authentication classes when
`ansible_base.authentication` is installed, so overrides in defaults.py would be lost.
"""

RESTRICT_FILTER_BACKEND = 'awx.external_auth.filters.RestrictLoginDataFilterBackend'

PIPELINE = (
    'social_core.pipeline.social_auth.social_details',
    'social_core.pipeline.social_auth.social_uid',
    'social_core.pipeline.social_auth.auth_allowed',
    'awx.external_auth.pipeline.check_authenticator_enabled',
    'awx.external_auth.pipeline.check_login_claims',
    'awx.external_auth.pipeline.lookup_link',
    'awx.external_auth.pipeline.resolve_user',
    'social_core.pipeline.social_auth.associate_user',
    'awx.external_auth.pipeline.sync_profile',
    'ansible_base.authentication.social_auth.capture_oauth_email_pipeline',
    'social_core.pipeline.social_auth.load_extra_data',
    'awx.external_auth.pipeline.apply_maps',
)

DAB_EXCEPTION_MIDDLEWARE = 'ansible_base.authentication.middleware.SocialExceptionHandlerMiddleware'
OWN_EXCEPTION_MIDDLEWARE = 'awx.external_auth.middleware.ExternalLoginMiddleware'
OAUTH2_REST_CLASS = 'ansible_base.oauth2_provider.authentication.LoggedOAuth2Authentication'
DAB_REST_CLASSES = (
    'ansible_base.authentication.session.SessionAuthentication',
    'ansible_base.authentication.bearer_authentication.BearerAuthentication',
)


def apply_external_auth_settings(dynaconf):
    if 'ansible_base.authentication' not in dynaconf.get('INSTALLED_APPS', []):
        return
    dynaconf.set('SOCIAL_AUTH_PIPELINE', PIPELINE)

    middleware = [OWN_EXCEPTION_MIDDLEWARE if m == DAB_EXCEPTION_MIDDLEWARE else m for m in dynaconf.get('MIDDLEWARE')]
    dynaconf.set('MIDDLEWARE', middleware)

    # Belfry keeps its own session and basic authentication for the REST API; the library's session class and its bearer
    # dispatcher (API authenticators, OAuth2) are not used, so the API behaves exactly as before for existing installs.
    rest = dict(dynaconf.get('REST_FRAMEWORK'))
    rest['DEFAULT_AUTHENTICATION_CLASSES'] = tuple(c for c in rest.get('DEFAULT_AUTHENTICATION_CLASSES', ()) if c not in DAB_REST_CLASSES)
    # API tokens (ansible_base.oauth2_provider) are still needed: the library only registers its OAuth2 class itself when the authentication
    # app is NOT installed, so add it here, the same as without external login. It only handles `Authorization: Bearer <local token>`.
    if 'ansible_base.oauth2_provider' in dynaconf.get('INSTALLED_APPS', []):
        rest['DEFAULT_AUTHENTICATION_CLASSES'] = (OAUTH2_REST_CLASS,) + tuple(rest['DEFAULT_AUTHENTICATION_CLASSES'])
    # Normal users may not filter or order lists through the login data of other users (see filters.py).
    backends = [b for b in rest.get('DEFAULT_FILTER_BACKENDS', ()) if b != RESTRICT_FILTER_BACKEND]
    rest['DEFAULT_FILTER_BACKENDS'] = [RESTRICT_FILTER_BACKEND, *backends]
    dynaconf.set('REST_FRAMEWORK', rest)

    # The session lasts SESSION_COOKIE_AGE like a password login, not as long as the access token of the provider.
    dynaconf.set('SOCIAL_AUTH_SESSION_EXPIRATION', False)
    dynaconf.set('SOCIAL_AUTH_SANITIZE_REDIRECTS', True)
