"""Time checks of the ID token: 60 seconds of clock difference for nbf and iat, nothing more for exp, nonce and maximum age."""

import time

import pytest
from django.contrib.auth.models import User

from awx.main.tests.functional.external_auth.test_login import failed, ok

pytestmark = pytest.mark.django_db


class TestClockDifference:
    @pytest.mark.parametrize('ahead', [0, 30, 55])
    @pytest.mark.parametrize('with_nbf', [True, False])
    def test_idp_clock_a_little_ahead_is_accepted(self, client, idp, authenticator, ahead, with_nbf):
        now = int(time.time()) + ahead
        ok(idp.login(client, authenticator, iat=now, nbf=now if with_nbf else None, exp=now + 3600))

    def test_idp_clock_far_ahead_is_refused(self, client, idp, authenticator):
        now = int(time.time()) + 120
        failed(idp.login(client, authenticator, iat=now, nbf=now, exp=now + 3600), 'invalid_token')
        assert not User.objects.exists()

    def test_nbf_alone_far_in_the_future_is_refused(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, nbf=int(time.time()) + 120), 'invalid_token')

    def test_expiry_gets_no_extra_time(self, client, idp, authenticator):
        now = int(time.time())
        failed(idp.login(client, authenticator, iat=now - 100, nbf=now - 100, exp=now - 30), 'invalid_token')
        assert not User.objects.exists()

    def test_maximum_age_is_unchanged(self, client, idp, authenticator):
        now = int(time.time())
        failed(idp.login(client, authenticator, iat=now - 700, nbf=now - 700, exp=now + 300), 'invalid_token')
        ok(idp.login(client, authenticator, iat=now - 500, nbf=now - 500, exp=now + 300))

    def test_nonsense_times_are_refused(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, nbf='soon'), 'invalid_token')
        failed(idp.login(client, authenticator, iat='now'), 'invalid_token')

    def test_wrong_nonce_is_still_refused(self, client, idp, authenticator):
        failed(idp.login(client, authenticator, nonce='not-the-nonce'), 'invalid_token')
