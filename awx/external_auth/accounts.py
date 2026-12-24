def is_external_account(user):
    """True if the user is linked to a login method (OIDC, later SAML). Such users never get a local password."""
    if user is None or not getattr(user, 'pk', None):
        return False
    from ansible_base.authentication.models import AuthenticatorUser

    return AuthenticatorUser.objects.filter(user_id=user.pk).exists()


def external_account_name(user):
    """Short type of the login method of an external user ('okta', 'entra_id', 'oidc'), else None."""
    if user is None or not getattr(user, 'pk', None):
        return None
    from ansible_base.authentication.models import AuthenticatorUser

    link = AuthenticatorUser.objects.filter(user_id=user.pk).select_related('provider').order_by('pk').first()
    return link.provider.type.rsplit('.', 1)[-1] if link else None
