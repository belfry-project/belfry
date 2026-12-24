"""Keep normal users from querying the identity data of other users through the generic list filters.

The list endpoints let a user filter and order by any relation of the objects they can see, for example
`/api/v2/users/?authenticator_users__uid__startswith=a`. For the login data (provider ids, which login method somebody uses)
that would allow guessing the ids of others step by step. Any path that goes through a model of the authentication apps is
therefore refused for everyone but superusers, at any depth (`created_by__authenticator_users__uid`, `teams__...`).
"""

from django.core.exceptions import FieldDoesNotExist
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied
from rest_framework.filters import BaseFilterBackend

RESTRICTED_APP_LABELS = frozenset({'dab_authentication', 'social_django', 'external_auth'})
QUERY_PREFIXES = ('or', 'and', 'not', 'chain')
NON_FILTER_PARAMS = frozenset({'page', 'page_size', 'format', 'search'})


def _field(model, name):
    try:
        return model._meta.get_field(name)
    except FieldDoesNotExist:
        alt = name.replace('_', '')
        return model._meta.fields_map.get(alt)


def goes_through_restricted_model(model, path):
    """True if the lookup path enters a model of a restricted app. Unknown names end the walk (they are lookups or errors)."""
    parts = [p for p in path.split('__') if p]
    while parts and parts[0] in QUERY_PREFIXES:
        parts.pop(0)
    for name in parts:
        if model is None:
            return False
        field = _field(model, name)
        if field is None:
            return False
        model = getattr(field, 'related_model', None)
        if model is not None and model._meta.app_label in RESTRICTED_APP_LABELS:
            return True
    return False


class RestrictLoginDataFilterBackend(BaseFilterBackend):
    """Runs before the other filter backends; superusers are not restricted."""

    def filter_queryset(self, request, queryset, view):
        user = getattr(request, 'user', None)
        if getattr(user, 'is_superuser', False):
            return queryset
        model = queryset.model
        paths = []
        for key, values in request.query_params.lists():
            if key in NON_FILTER_PARAMS:
                continue
            if key == 'order_by':
                for value in values:
                    paths.extend(item.lstrip('-') for item in value.split(','))
            else:
                paths.append(key)
        for path in paths:
            if goes_through_restricted_model(model, path):
                raise PermissionDenied(_('Filtering and ordering on login method data is not allowed.'))
        return queryset
