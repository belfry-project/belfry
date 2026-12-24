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


def external_account_names(user_ids):
    """{user id: login type} for the given users, in one query (for lists of users)."""
    from ansible_base.authentication.models import AuthenticatorUser

    names = {}
    for user_id, type_ in AuthenticatorUser.objects.filter(user_id__in=list(user_ids)).order_by('-pk').values_list('user_id', 'provider__type'):
        names[user_id] = type_.rsplit('.', 1)[-1]  # ordered by -pk, so the oldest link wins
    return names
