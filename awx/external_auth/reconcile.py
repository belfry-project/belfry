"""Role reconciliation that cannot fail silently.

django-ansible-base catches every exception of reconcile_user_claims and only logs it, so a login would continue with the OLD
roles, possibly rights that were just withdrawn. This class (set as ANSIBLE_BASE_AUTHENTICATOR_RECONCILE_MODULE) rolls the
partial work back and remembers the failure on the user object; the pipeline step apply_maps then refuses the login.
"""

import logging

from django.db import transaction

from ansible_base.authentication.utils.claims import ReconcileUser as LibraryReconcileUser

logger = logging.getLogger('awx.external_auth.reconcile')

FAILURE_ATTRIBUTE = '_external_auth_reconcile_failure'


class ReconcileUser(LibraryReconcileUser):
    @classmethod
    def reconcile_user_claims(cls, user, authenticator_user):
        try:
            with transaction.atomic():
                super().reconcile_user_claims(user, authenticator_user)
        except Exception as exc:
            logger.exception('Could not apply the roles of user %s, the login is refused', user.username)
            setattr(user, FAILURE_ATTRIBUTE, exc)
            raise
