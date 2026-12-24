"""Login redirect handling for the SSO callback.

* success: the same cookies as the password login (`userLoggedIn`, `X-API-Session-Cookie-Name`) so the UI behaves the same
* failure: `/?auth_failed=<code>` where code is one of errors.*.code, never claim values or secrets
"""

import logging
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import json

import requests
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponseNotFound, HttpResponseRedirect
from social_core import exceptions as social_exceptions

from ansible_base.authentication.middleware import SocialExceptionHandlerMiddleware
from ansible_base.authentication.models import Authenticator

from awx.external_auth import errors

logger = logging.getLogger('awx.external_auth.middleware')


def error_code_for(exception):
    if isinstance(exception, errors.ExternalLoginError):
        return exception.code
    if isinstance(exception, (social_exceptions.AuthStateMissing, social_exceptions.AuthStateForbidden)):
        return 'invalid_state'
    if isinstance(exception, social_exceptions.AuthCanceled):
        return 'canceled'
    if isinstance(exception, social_exceptions.AuthConnectionError):
        return 'provider_unavailable'
    if isinstance(exception, social_exceptions.AuthMissingParameter):
        return 'provider_misconfigured'
    if isinstance(exception, (social_exceptions.AuthTokenError, social_exceptions.AuthForbidden)):
        return 'invalid_token'
    if isinstance(exception, (requests.RequestException, json.JSONDecodeError)):
        return 'provider_unavailable'
    return 'login_refused'


def error_url(code):
    parts = urlsplit(getattr(settings, 'LOGIN_ERROR_URL', '/?auth_failed'))
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != 'auth_failed']
    query.append(('auth_failed', code))
    return urlunsplit(('', '', parts.path or '/', urlencode(query), ''))


class ExternalLoginMiddleware(SocialExceptionHandlerMiddleware):
    """Replaces the library exception middleware: also handles provider outages and adds the error code."""

    def __call__(self, request):
        return self.process_response(request, self.get_response(request))

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = getattr(request, 'resolver_match', None)
        if match is None or match.namespace != 'social':
            return None
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            if match.url_name == 'begin':
                # Starting a login while logged in means a new login, not adding a login method to the current account
                logout(request)
            elif match.url_name == 'complete':
                # The library would treat the callback as "connect this identity to the current user" and not log in at all
                request.user = AnonymousUser()
        return None

    def process_exception(self, request, exception):
        strategy = getattr(request, 'social_strategy', None)
        if strategy is None:
            return None
        if isinstance(exception, Authenticator.DoesNotExist):
            return HttpResponseNotFound()
        if isinstance(exception, (requests.RequestException, json.JSONDecodeError)):
            # discovery, token or jwks endpoint failed or answered garbage: a login problem, not a server error
            logger.warning('Identity provider call failed: %s', exception.__class__.__name__)
            return HttpResponseRedirect(error_url('provider_unavailable'))
        return super().process_exception(request, exception)

    def get_redirect_uri(self, request, exception):
        super().get_redirect_uri(request, exception)  # logs
        return error_url(error_code_for(exception))

    def process_response(self, request, response):
        match = getattr(request, 'resolver_match', None)
        if match is not None and match.namespace == 'social' and match.url_name == 'begin':
            cookie = getattr(request, '_external_login_cookie', None)
            if cookie:
                response.set_cookie(**cookie)  # SAML: binds the login to this browser, see plugins/saml.py
            return response
        if match is None or match.namespace != 'social' or match.url_name != 'complete':
            return response
        clear = getattr(request, '_external_login_clear_cookie', None)
        if clear:
            # the same attributes as when it was set, otherwise a SameSite=None cookie is not replaced by the browser
            response.set_cookie(clear['key'], '', max_age=0, path=clear['path'], secure=True, httponly=True, samesite='None')
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            if response.status_code in (301, 302, 303, 307, 308):
                target = getattr(request, '_external_login_next', '')
                if target:
                    response['Location'] = target  # sanitized when the login was started (SAML keeps it server side)
                response.set_cookie(
                    'userLoggedIn', 'true', secure=getattr(settings, 'SESSION_COOKIE_SECURE', False), samesite=getattr(settings, 'USER_COOKIE_SAMESITE', 'Lax')
                )
                response['X-API-Session-Cookie-Name'] = getattr(settings, 'SESSION_COOKIE_NAME', 'awx_sessionid')
            return response
        session = getattr(request, 'session', None)
        code = session.pop(errors.SESSION_KEY, None) if session is not None else None
        if response.status_code in (301, 302, 303, 307, 308) and 'auth_failed' in response.get('Location', '') and 'auth_failed=' not in response['Location']:
            response['Location'] = error_url(code or 'login_refused')
        return response
