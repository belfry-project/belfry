"""Shared state of SAML logins.

Both tables live in the database on purpose: Belfry runs as several processes (uwsgi workers) and, with more than one replica,
as several pods. The cache is a Redis per pod, so it cannot be used to remember a login request or a used assertion.
"""

import hashlib
import secrets
from datetime import timedelta

from django.db import models
from django.utils import timezone

STATE_LIFETIME = timedelta(minutes=10)


def hash_secret(value):
    return hashlib.sha256(value.encode()).hexdigest()


class SamlLoginState(models.Model):
    """One started SAML login. Created when the user is sent to the identity provider, consumed once by the callback.

    `state` is sent as RelayState (it is visible to the identity provider and the browser, so it only is a handle).
    `binding_hash` is the hash of a secret held in a cookie of the browser that started the login: only that browser
    can finish it, so a response meant for somebody else (login CSRF) is refused.
    """

    state = models.CharField(max_length=64, primary_key=True)
    authenticator_slug = models.CharField(max_length=512)
    request_id = models.CharField(max_length=128)
    binding_hash = models.CharField(max_length=64)
    next_url = models.CharField(max_length=2048, blank=True, default='')
    created = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        app_label = 'external_auth'

    @classmethod
    def new_state(cls):
        return secrets.token_urlsafe(24)

    @classmethod
    def start(cls, state, authenticator_slug, request_id, next_url=''):
        """Store the login. Returns the binding secret; it is only ever sent to the browser, as a cookie."""
        cls.objects.filter(created__lt=timezone.now() - STATE_LIFETIME).delete()
        binding = secrets.token_urlsafe(32)
        cls.objects.create(state=state, authenticator_slug=authenticator_slug, request_id=request_id, binding_hash=hash_secret(binding), next_url=next_url)
        return binding

    @classmethod
    def consume(cls, authenticator_slug, state, binding):
        """Return the state row if state and binding secret belong together, and use it up. None otherwise.

        The row is deleted in the same step that returns it, so two callbacks with the same state (two processes, a replayed
        POST) cannot both succeed.
        """
        if not state or not binding or len(state) > 64 or len(binding) > 128:
            return None
        row = cls.objects.filter(state=state, authenticator_slug=authenticator_slug).first()
        if row is None or not secrets.compare_digest(row.binding_hash, hash_secret(binding)):
            return None  # not deleted: somebody that does not hold the cookie must not be able to burn another user's login
        if cls.objects.filter(state=state).delete()[0] != 1:
            return None
        if row.created < timezone.now() - STATE_LIFETIME:
            return None
        return row


class SamlSeenAssertion(models.Model):
    """Assertion ids that were accepted; an assertion can be used once. Kept until the assertion cannot be valid any more."""

    authenticator_slug = models.CharField(max_length=512)
    assertion_id = models.CharField(max_length=256)
    expires = models.DateTimeField(db_index=True)

    class Meta:
        app_label = 'external_auth'
        constraints = [models.UniqueConstraint(fields=['authenticator_slug', 'assertion_id'], name='external_auth_saml_assertion_once')]

    @classmethod
    def use(cls, authenticator_slug, assertion_id, expires):
        """Record the assertion. False if it was seen before (the unique constraint decides, also across processes)."""
        from django.db import IntegrityError, transaction

        cls.objects.filter(expires__lt=timezone.now()).delete()
        try:
            with transaction.atomic():
                cls.objects.create(authenticator_slug=authenticator_slug, assertion_id=assertion_id, expires=expires)
        except IntegrityError:
            return False
        return True
