# Copyright (c) 2015 Ansible, Inc.
# All Rights Reserved.

# Python
import logging

# Django
from django.conf import settings
from django.utils.encoding import smart_str

# Django
from django.utils.translation import gettext_lazy as _

# Django REST Framework
from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import SAFE_METHODS

# drf-spectacular
from drf_spectacular.authentication import BasicScheme, SessionScheme
from drf_spectacular.extensions import OpenApiAuthenticationExtension

logger = logging.getLogger('awx.api.authentication')


class LoggedBasicAuthentication(authentication.BasicAuthentication):
    def authenticate(self, request):
        if not settings.AUTH_BASIC_ENABLED:
            return
        ret = super(LoggedBasicAuthentication, self).authenticate(request)
        if ret:
            username = ret[0].username if ret[0] else '<none>'
            logger.info(smart_str("User {} performed a {} to {} through the API".format(username, request.method, request.path)))
        return ret

    def authenticate_header(self, request):
        if not settings.AUTH_BASIC_ENABLED:
            return
        return super(LoggedBasicAuthentication, self).authenticate_header(request)


class SessionAuthentication(authentication.SessionAuthentication):
    def authenticate_header(self, request):
        return 'Session'


# Describe the authentication classes in the OpenAPI schema (cookieAuth, basicAuth), so the
# API explorer at /api/v2/docs/ offers them under "Authorize". They are defined here because
# drf-spectacular needs them registered before it inspects the views' authenticators.
class SessionAuthenticationScheme(SessionScheme):
    target_class = SessionAuthentication


class LoggedBasicAuthenticationScheme(BasicScheme):
    target_class = LoggedBasicAuthentication


# Describe API tokens as plain `Authorization: Bearer <token>` in the API explorer. The library describes them as an
# OAuth 2 flow with authorize and password-grant URLs, which Belfry does not offer. The priority is higher than the
# library's own description.
class TokenAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = 'ansible_base.oauth2_provider.authentication.LoggedOAuth2Authentication'
    name = 'tokenAuth'
    priority = 2

    def get_security_definition(self, auto_schema):
        return {
            'type': 'http',
            'scheme': 'bearer',
            'description': 'An API token, created at /api/v2/tokens/ or in the web UI. Send it as `Authorization: Bearer <token>`.',
        }


if 'ansible_base.authentication' in settings.INSTALLED_APPS:
    # With the authentication app of the library the same tokens arrive through its dispatching class.
    class BearerAuthenticationScheme(TokenAuthenticationScheme):
        target_class = 'ansible_base.authentication.bearer_authentication.BearerAuthentication'


def get_token_scopes(request):
    """The scopes of the API token the request was made with, or None when it did not use a token."""
    scope = getattr(getattr(request, 'auth', None), 'scope', None)
    if not isinstance(scope, str):
        return None
    return scope.split()


def enforce_token_restrictions(request):
    """
    Checks that apply to requests made with an API token. Called for every view (see awx.api.generics.APIView):

    - a token can only do what its scope allows: `read` is enough for GET, HEAD and OPTIONS, anything else needs `write`;
    - tokens of inactive users are refused;
    - tokens of users who sign in through an external provider are refused, unless ALLOW_OAUTH2_FOR_EXTERNAL_USERS is on.

    Requests that do not use a token (session, basic authentication, JWT of the platform) are not affected.
    """
    scopes = get_token_scopes(request)
    if scopes is None:
        return
    user = request.user
    # Read by the user capabilities of the serializers (see awx.main.access)
    setattr(user, 'oauth_scopes', scopes)
    needed = 'read' if request.method in SAFE_METHODS else 'write'
    if needed not in scopes and not (needed == 'read' and 'write' in scopes):  # write includes read
        raise PermissionDenied(_('The scope of this API token does not allow this request (needs the "%(scope)s" scope).') % {'scope': needed})
    if not user.is_active:
        raise AuthenticationFailed(_('User inactive or deleted.'))
    if not settings.ALLOW_OAUTH2_FOR_EXTERNAL_USERS:
        from ansible_base.oauth2_provider.utils import is_external_account

        if is_external_account(user):
            raise PermissionDenied(_('API tokens of users who sign in through an external provider are not accepted (ALLOW_OAUTH2_FOR_EXTERNAL_USERS is off).'))
