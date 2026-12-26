"""Linking of migrated users ignores the letter case of the user name (only when exactly one user matches)."""

import pytest
from django.contrib.auth.models import User

from ansible_base.authentication.models import AuthenticatorUser

from awx.main.tests.functional.external_auth.conftest import OIDC
from awx.main.tests.functional.external_auth.test_login import ok

pytestmark = pytest.mark.django_db


class TestLinkingIgnoresLetterCase:
    @pytest.fixture
    def linking(self, make_authenticator, idp):
        return make_authenticator(OIDC, idp, LINK_EXISTING_USERS=True)

    def migrated(self, name):
        user = User(username=name, email=f'{name.lower()}@old.example.com')
        user.set_unusable_password()
        user.save()
        return user

    def test_other_case_links_the_one_user(self, client, idp, linking):
        existing = self.migrated('Alice')
        ok(idp.login(client, linking, preferred_username='alice', email='someone@example.com'))
        assert AuthenticatorUser.objects.get().user.pk == existing.pk
        assert User.objects.count() == 1

    def test_two_users_that_differ_in_case_do_not_link(self, client, idp, linking):
        first, second = self.migrated('Alice'), self.migrated('ALICE')
        ok(idp.login(client, linking, preferred_username='alice', email='someone@example.com'))
        assert AuthenticatorUser.objects.get().user.pk not in (first.pk, second.pk)

    def test_other_conditions_still_apply(self, client, idp, linking):
        existing = self.migrated('Alice')
        existing.set_password('secret-pw')
        existing.save()
        ok(idp.login(client, linking, preferred_username='alice', email='someone@example.com'))
        assert AuthenticatorUser.objects.get().user.pk != existing.pk


class TestLettersThatOnlyTheDatabaseTreatsAsEqual:
    """UPPER() in the database turns the dotless i, the long s and the Kelvin sign into ASCII letters. Only A to Z are compared ignoring case."""

    @pytest.fixture
    def linking(self, make_authenticator, idp):
        return make_authenticator(OIDC, idp, LINK_EXISTING_USERS=True)

    @pytest.mark.parametrize(
        'existing, from_provider',
        [('Isaac', 'ısaac'), ('sam', 'ſam'), ('kim', 'Kim'), ('ısaac', 'Isaac'), ('ſam', 'sam'), ('Kim', 'kim')],
        ids=['dotless-i', 'long-s', 'kelvin', 'dotless-i-existing', 'long-s-existing', 'kelvin-existing'],
    )
    def test_such_names_are_other_names(self, client, idp, linking, existing, from_provider):
        user = User(username=existing, email='x@old.example.com')
        user.set_unusable_password()
        user.save()
        ok(idp.login(client, linking, preferred_username=from_provider, email='someone@example.com'))
        assert AuthenticatorUser.objects.get().user.pk != user.pk

    def test_ascii_letters_still_match_in_any_case(self, client, idp, linking):
        user = User(username='Kim.Lee', email='x@old.example.com')
        user.set_unusable_password()
        user.save()
        ok(idp.login(client, linking, preferred_username='kIM.lEE', email='someone@example.com'))
        assert AuthenticatorUser.objects.get().user.pk == user.pk
