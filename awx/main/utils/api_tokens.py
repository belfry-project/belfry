# Helpers for API tokens (ansible_base.oauth2_provider access tokens)
import logging
from datetime import timedelta

from django.utils.timezone import now

logger = logging.getLogger('awx.main.utils.api_tokens')

# Expired tokens are refused right away. They are kept this long so that the owner can still see in the
# token list why a script stopped working, then they are removed.
EXPIRED_TOKEN_GRACE = timedelta(days=7)


def delete_expired_tokens(grace=EXPIRED_TOKEN_GRACE):
    """Remove API tokens that expired more than `grace` ago. Returns the number of tokens removed."""
    from ansible_base.oauth2_provider.models import OAuth2AccessToken

    removed, _details = OAuth2AccessToken.objects.filter(expires__lt=now() - grace).delete()
    if removed:
        logger.info(f'Removed {removed} expired API token(s)')
    return removed


def authentication_kind(request):
    """How the request was authenticated: session, basic, token (or the name of another class)."""
    authenticator = getattr(request, 'successful_authenticator', None)
    name = type(authenticator).__name__.lower() if authenticator is not None else ''
    for kind, words in (('session', ('session',)), ('basic', ('basic',)), ('token', ('oauth', 'bearer', 'token'))):
        if any(word in name for word in words):
            return kind
    return name or None


def record_token_activity(operation, token, actor=None, changes=None, authenticated_with=None):
    """
    Audit trail: write an activity stream entry for an API token that was created, changed or revoked.

    The entry says who did it, for which user, and the scope, expiry and description. It never contains the token or its hash.
    """
    import json

    from django.db import connection

    from awx.main.models import ActivityStream
    from awx.main.signals import activity_stream_enabled, emit_activity_stream_change

    if not activity_stream_enabled:
        return None
    data = {
        'id': token.pk,
        'user': token.user.username if token.user_id else None,
        'user_id': token.user_id,
        'scope': token.scope,
        'expires': token.expires.isoformat() if token.expires else None,
        'description': token.description,
    }
    if changes:
        data['changes'] = changes
    if authenticated_with:
        data['authenticated_with'] = authenticated_with
    entry = ActivityStream(operation=operation, object1='o_auth2_access_token', changes=json.dumps(data), actor=actor if getattr(actor, 'pk', None) else None)
    entry.save()
    if token.user_id:
        entry.user.add(token.user_id)  # shows up under /users/N/activity_stream/ of the owner
    connection.on_commit(lambda: emit_activity_stream_change(entry))
    return entry
