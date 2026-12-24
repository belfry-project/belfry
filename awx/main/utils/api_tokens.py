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
