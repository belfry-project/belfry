# Authentication of websocket connections. Same as ansible_base.lib.channels.middleware.DrfAuthMiddlewareStack (the
# API's authentication classes), plus the checks for API tokens that the API runs for every request: a websocket is a
# read-only channel, so a token needs the read (or write) scope, and the token of an inactive or external user is refused.
import logging

from channels.auth import get_user as get_session_user
from channels.db import database_sync_to_async
from channels.security.websocket import WebsocketDenier
from channels.sessions import CookieMiddleware, SessionMiddleware
from django.contrib.auth import get_user_model
from django.http import HttpRequest
from rest_framework.request import Request
from rest_framework.settings import api_settings

from ansible_base.lib.channels.middleware import DrfAuthMiddleware as LibraryDrfAuthMiddleware, _http_key

from awx.api.authentication import enforce_token_restrictions
from awx.external_auth.session import session_allowed

logger = logging.getLogger('awx.main.utils.websocket_auth')


@database_sync_to_async
def _get_authenticated_user(scope: dict):
    request = HttpRequest()
    request.method = 'GET'
    request.META = {_http_key(k.decode()): v.decode() for (k, v) in scope["headers"]}
    auth_classes = [auth() for auth in api_settings.DEFAULT_AUTHENTICATION_CLASSES]
    try:
        drf_request = Request(request, authenticators=auth_classes)
        user = drf_request.user
        enforce_token_restrictions(drf_request)
        return user
    except Exception:
        return None


class DrfAuthMiddleware(LibraryDrfAuthMiddleware):
    async def __call__(self, scope, receive, send):
        session_user = await get_session_user(scope)
        # a session made by a login method that is switched off, or that the user is no longer linked to, is not a login
        if session_user and session_user.is_authenticated and not await database_sync_to_async(session_allowed)(scope['session'], session_user):
            session_user = None
        if session_user and session_user.is_authenticated:
            user = session_user
        else:
            user = await _get_authenticated_user(scope)

        if not user or not isinstance(user, get_user_model()):
            logger.error("Websocket connection does not provide valid authentication")
            denier = WebsocketDenier()
            return await denier(scope, receive, send)

        scope["user"] = user

        return await self.inner(scope, receive, send)


def DrfAuthMiddlewareStack(inner):  # noqa: N802
    return CookieMiddleware(SessionMiddleware(DrfAuthMiddleware(inner)))
