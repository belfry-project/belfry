import hashlib
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.utils.timezone import now

from ansible_base.lib.utils.hashing import hash_string

from awx.main.tests.functional.api.test_api_tokens import api

ARCHIVE = 'legacy_auth_oauth2accesstoken'


def sha(token):
    return hash_string(token, hasher=hashlib.sha256, algo='sha256')


def create_archive():
    """The archive table as main migration 0204 writes it"""
    with connection.cursor() as cursor:
        cursor.execute(
            f'CREATE TABLE {ARCHIVE} (id integer PRIMARY KEY, user_id integer, application_id integer, scope text, expires timestamp, created timestamp, '
            'modified timestamp, description text, last_used timestamp, token_sha256 varchar(255))'
        )


def archive_row(
    pk, token, user_id, scope='write', application_id=None, expires=None, description='', last_used=None, token_sha256=None, created=None, modified=None
):
    created = created or now() - timedelta(days=100)
    row = [
        pk,
        user_id,
        application_id,
        scope,
        expires or now() + timedelta(days=30),
        created,
        modified or created,
        description,
        last_used,
        sha(token) if token_sha256 is None else token_sha256,
    ]
    with connection.cursor() as cursor:
        cursor.execute(f'INSERT INTO {ARCHIVE} VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)', row)


import importlib

from django.apps import apps as real_apps
from django.contrib.auth.models import User


def run_import():
    module = importlib.import_module('awx.main.migrations.0214_import_api_tokens')
    with connection.schema_editor(atomic=False) as editor:
        module.import_personal_tokens(real_apps, editor)


@pytest.fixture
def archive(transactional_db):
    with connection.cursor() as cursor:
        cursor.execute(f'DROP TABLE IF EXISTS {ARCHIVE}')
    create_archive()
    yield
    with connection.cursor() as cursor:
        cursor.execute(f'DROP TABLE IF EXISTS {ARCHIVE}')


@pytest.mark.django_db(transaction=True)
class TestImportFunction:
    """The same checks as in migrations/test_import_api_tokens.py, but calling the migration function on the test database (no --migrations needed)."""

    def test_no_archive_table(self):
        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        run_import()
        assert OAuth2AccessToken.objects.count() == 0

    def test_import(self, archive):
        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        alice = User.objects.create(username='alice')
        created = now() - timedelta(days=200)
        used = now() - timedelta(days=2)
        expires = now() + timedelta(days=40)
        archive_row(1, 'plain-one', alice.pk, scope='write', description='ci', expires=expires, last_used=used, created=created)
        archive_row(2, 'plain-two', alice.pk, scope='read')
        archive_row(3, 'expired', alice.pk, expires=now() - timedelta(seconds=5))
        archive_row(4, 'of-an-application', alice.pk, application_id=7)
        archive_row(5, 'user-is-gone', 99999)
        archive_row(6, 'no-hash', alice.pk, token_sha256='')
        archive_row(7, 'plain-in-hash-column', alice.pk, token_sha256='plain-in-hash-column')
        archive_row(8, 'short-hash', alice.pk, token_sha256='$sha256$abc')
        run_import()
        assert sorted(OAuth2AccessToken.objects.values_list('token', flat=True)) == sorted([sha('plain-one'), sha('plain-two')])
        one = OAuth2AccessToken.objects.get(token=sha('plain-one'))
        assert (one.user_id, one.scope, one.description, one.application_id) == (alice.pk, 'write', 'ci', None)
        assert abs(one.expires - expires) < timedelta(seconds=1)
        assert abs(one.created - created) < timedelta(seconds=1)
        assert abs(one.last_used - used) < timedelta(seconds=1)
        # the old plain value works in the API, the hash itself does not
        assert api(token='plain-one').get('/api/v2/me/').status_code == 200
        assert api(token='plain-one').post('/api/v2/tokens/', {}).status_code == 201
        assert api(token='plain-two').post('/api/v2/tokens/', {}).status_code == 403
        assert api(token=sha('plain-one')).get('/api/v2/me/').status_code == 401
        # the archive is untouched
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT count(*) FROM {ARCHIVE}')
            assert cursor.fetchone()[0] == 8
        # running again adds nothing
        count = OAuth2AccessToken.objects.count()
        run_import()
        assert OAuth2AccessToken.objects.count() == count

    @pytest.mark.parametrize(
        'scope,imported',
        [('write', 'write'), ('read', 'read'), ('read write', 'read write'), ('write write', 'write'), ('', 'read'), ('admin', 'read'), ('openid', 'read')],
    )
    def test_scopes(self, archive, scope, imported):
        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        alice = User.objects.create(username='alice')
        archive_row(1, 'tok', alice.pk, scope=scope)
        run_import()
        assert OAuth2AccessToken.objects.get().scope == imported

    def test_many_tokens(self, archive):
        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        alice = User.objects.create(username='alice')
        with transaction.atomic():  # one commit, not 1200
            for i in range(1, 1201):
                archive_row(i, f'token-{i}', alice.pk)
        run_import()
        assert OAuth2AccessToken.objects.count() == 1200
