from django.utils.translation import gettext_lazy as _
from rest_framework import permissions


class IsSuperuser(permissions.BasePermission):
    """Only superusers; system auditors and ordinary users get a 403, anonymous clients a 401."""

    message = _('Only a system administrator can manage login methods.')

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)


def restrict_authenticator_views():
    """Make every management view of ansible_base.authentication superuser-only.

    The library views inherit the permission class of the host (ModelAccessPermission), which allows reads for any logged in
    user when a view has no model. Only ui_auth (the login page) stays public.
    """
    from ansible_base.authentication import views

    for name in ('AuthenticatorViewSet', 'AuthenticatorMapViewSet', 'AuthenticatorPluginView', 'TriggerDefinitionView'):
        view = getattr(views, name, None)
        if view is not None:
            view.permission_classes = [IsSuperuser]
