import hashlib
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils.timezone import now

from ansible_base.lib.utils.hashing import hash_string

from awx.main.tests.functional.api.test_api_tokens import api

LATEST = ('main', '0214_import_api_tokens')
BEFORE = ('main', '0213_convert_system_auditor_definition')
ARCHIVE = 'legacy_auth_oauth2accesstoken'


def sha(token):
    return hash_string(token, hasher=hashlib.sha256, algo='sha256')


def create_archive():
    """The archive table as main migration 0204 writes it"""
    with connection.cursor() as cursor:
        cursor.execute(f'DROP TABLE IF EXISTS {ARCHIVE}')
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


@pytest.mark.django_db
class TestImportApiTokens:
    def test_no_archive_table_is_nothing_to_do(self, migrator):
        migrator.apply_initial_migration(BEFORE)
        state = migrator.apply_tested_migration(LATEST)
        assert state.apps.get_model('dab_oauth2_provider', 'OAuth2AccessToken').objects.count() == 0

    def test_personal_tokens_are_imported(self, migrator):
        old = migrator.apply_initial_migration(BEFORE)
        User = old.apps.get_model('auth', 'User')
        alice = User.objects.create(username='alice')
        create_archive()
        created = now() - timedelta(days=200)
        used = now() - timedelta(days=2)
        expires = now() + timedelta(days=40)
        archive_row(1, 'plain-token-one', alice.pk, scope='write', description='ci', expires=expires, last_used=used, created=created)
        archive_row(2, 'plain-token-two', alice.pk, scope='read')
        migrator.apply_tested_migration(LATEST)

        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        one = OAuth2AccessToken.objects.get(token=sha('plain-token-one'))
        assert (one.user_id, one.scope, one.description, one.application_id) == (alice.pk, 'write', 'ci', None)
        assert abs(one.expires - expires) < timedelta(seconds=1)  # not extended
        assert abs(one.created - created) < timedelta(seconds=1)
        assert abs(one.last_used - used) < timedelta(seconds=1)
        assert OAuth2AccessToken.objects.get(token=sha('plain-token-two')).scope == 'read'
        # nothing in the table is the plain token
        assert not OAuth2AccessToken.objects.filter(token__in=['plain-token-one', 'plain-token-two']).exists()

    def test_imported_token_works_in_the_api_with_its_old_value(self, migrator):
        old = migrator.apply_initial_migration(BEFORE)
        User = old.apps.get_model('auth', 'User')
        alice = User.objects.create(username='alice')
        create_archive()
        archive_row(1, 'AWX-24-token-value', alice.pk, scope='read')
        archive_row(2, 'AWX-24-write-token', alice.pk, scope='write')
        migrator.apply_tested_migration(LATEST)

        assert api(token='AWX-24-token-value').get('/api/v2/me/').data['results'][0]['username'] == 'alice'
        # the scope of 24.6.1 is enforced
        assert api(token='AWX-24-token-value').post('/api/v2/tokens/', {}).status_code == 403
        assert api(token='AWX-24-write-token').post('/api/v2/tokens/', {}).status_code == 201
        assert api(token='the-hash-is-not-a-token').get('/api/v2/me/').status_code == 401
        assert api(token=sha('AWX-24-token-value')).get('/api/v2/me/').status_code == 401

    def test_what_is_not_imported(self, migrator):
        old = migrator.apply_initial_migration(BEFORE)
        User = old.apps.get_model('auth', 'User')
        alice = User.objects.create(username='alice')
        create_archive()
        archive_row(1, 'good', alice.pk)
        archive_row(2, 'expired', alice.pk, expires=now() - timedelta(seconds=5))
        archive_row(3, 'of-an-application', alice.pk, application_id=7)
        archive_row(4, 'user-is-gone', 99999)
        archive_row(5, 'no-hash', alice.pk, token_sha256='')
        archive_row(6, 'plain-text-in-the-hash-column', alice.pk, token_sha256='plain-text-in-the-hash-column')
        archive_row(7, 'wrong-hash-format', alice.pk, token_sha256='$sha256$abc')
        migrator.apply_tested_migration(LATEST)

        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        assert list(OAuth2AccessToken.objects.values_list('token', flat=True)) == [sha('good')]
        # the archive is left as it was
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT count(*) FROM {ARCHIVE}')
            assert cursor.fetchone()[0] == 7

    def test_scopes(self, migrator):
        old = migrator.apply_initial_migration(BEFORE)
        User = old.apps.get_model('auth', 'User')
        alice = User.objects.create(username='alice')
        create_archive()
        cases = [
            ('write', 'write'),
            ('read', 'read'),
            ('read write', 'read write'),
            ('write write', 'write'),
            ('', 'read'),
            ('admin', 'read'),
            ('openid', 'read'),
        ]
        for pk, (scope, _imported) in enumerate(cases, start=1):
            archive_row(pk, f'tok-{pk}', alice.pk, scope=scope)
        migrator.apply_tested_migration(LATEST)

        from ansible_base.oauth2_provider.models import OAuth2AccessToken

        for pk, (scope, imported) in enumerate(cases, start=1):
            assert OAuth2AccessToken.objects.get(token=sha(f'tok-{pk}')).scope == imported, scope

    def test_can_run_again(self, migrator):
        old = migrator.apply_initial_migration(BEFORE)
        User = old.apps.get_model('auth', 'User')
        alice = User.objects.create(username='alice')
        create_archive()
        archive_row(1, 'tok', alice.pk)
        state = migrator.apply_tested_migration(LATEST)

        import importlib

        from django.db import connection as conn

        module = importlib.import_module('awx.main.migrations.0214_import_api_tokens')
        with conn.schema_editor() as editor:
            module.import_personal_tokens(state.apps, editor)
        assert state.apps.get_model('dab_oauth2_provider', 'OAuth2AccessToken').objects.count() == 1

    def test_many_tokens(self, migrator):
        old = migrator.apply_initial_migration(BEFORE)
        User = old.apps.get_model('auth', 'User')
        alice = User.objects.create(username='alice')
        create_archive()
        with transaction.atomic():  # one commit, not 1200
            for i in range(1, 1201):
                archive_row(i, f'token-{i}', alice.pk)
        state = migrator.apply_tested_migration(LATEST)
        assert state.apps.get_model('dab_oauth2_provider', 'OAuth2AccessToken').objects.count() == 1200


@pytest.fixture
def no_archive_tables():
    # the migration reverse is a no-op, so archive tables of an earlier test survive in the test database
    with connection.cursor() as cursor:
        for table in ('legacy_auth_profile', 'legacy_auth_userenterpriseauth', 'legacy_auth_oauth2application', ARCHIVE):
            cursor.execute(f'DROP TABLE IF EXISTS {table}')


@pytest.mark.django_db
@pytest.mark.usefixtures('no_archive_tables')
class TestFromAwx24:
    """A database with the AWX 24.6.1 token tables: migration 0204 archives the tokens (hash only), 0214 imports the personal ones."""

    def test_original_plain_token_works_after_both_migrations(self, migrator):
        old = migrator.apply_initial_migration(('main', '0203_remove_team_of_teams'))
        User = old.apps.get_model('auth', 'User')
        App = old.apps.get_model('main', 'OAuth2Application')
        Token = old.apps.get_model('main', 'OAuth2AccessToken')
        user = User.objects.create(username='alice')
        app = App.objects.create(name='app', user=user, client_type='confidential', authorization_grant_type='password', redirect_uris='')
        in_a_year = now() + timedelta(days=365)
        Token.objects.create(user=user, token='awx-24-personal-write', scope='write', expires=in_a_year, description='ci')
        Token.objects.create(user=user, token='awx-24-personal-read', scope='read', expires=in_a_year)
        Token.objects.create(user=user, token='awx-24-expired', scope='write', expires=now() - timedelta(days=1))
        app_token = Token.objects.create(user=user, token='awx-24-of-an-application', scope='write', expires=in_a_year)
        with connection.cursor() as cursor:
            # in databases that came from AWX this column was added by the oauth2_provider app
            cursor.execute('ALTER TABLE main_oauth2accesstoken ADD COLUMN application_id integer')
            cursor.execute('UPDATE main_oauth2accesstoken SET application_id = %s WHERE id = %s', [app.pk, app_token.pk])

        # The history of AWX 24.6.1: oauth2_provider migrated (with the swapped models of main), dab_oauth2_provider unknown, and the
        # three tables of that app. Without the repair that `migrate` makes first, the next call stops with InconsistentMigrationHistory.
        recorder = MigrationRecorder(connection)
        recorder.Migration.objects.filter(app__in=('oauth2_provider', 'dab_oauth2_provider')).delete()
        for name in ('0001_initial', '0002_auto_20190406_1805', '0003_auto_20201211_1314', '0004_auto_20200902_2022', '0005_auto_20211222_2352'):
            recorder.record_applied('oauth2_provider', name)
        with connection.cursor() as cursor:
            for table in ('oauth2_provider_grant', 'oauth2_provider_refreshtoken', 'oauth2_provider_idtoken'):
                cursor.execute(f'DROP TABLE IF EXISTS {table}')
                cursor.execute(f'CREATE TABLE {table} (id integer PRIMARY KEY)')

        migrator.apply_tested_migration(LATEST)
        # the API needs the tables of all apps (resource registry, ...): finish the remaining migrations like an upgrade does
        from django.core.management import call_command

        call_command('migrate', verbosity=0, interactive=False)

        first = {
            app: recorder.Migration.objects.filter(app=app, name='0001_initial').order_by('id').values_list('id', flat=True).first()
            for app in ('oauth2_provider', 'dab_oauth2_provider')
        }
        assert first['dab_oauth2_provider'] < first['oauth2_provider'], first  # applied again, in the right order
        assert recorder.Migration.objects.filter(app='oauth2_provider').count() >= 5
        for table in ('oauth2_provider_refreshtoken', 'oauth2_provider_idtoken'):
            assert table not in connection.introspection.table_names()

        assert api(token='awx-24-personal-write').get('/api/v2/me/').data['results'][0]['username'] == 'alice'
        assert api(token='awx-24-personal-write').post('/api/v2/tokens/', {'description': 'new'}).status_code == 201
        assert api(token='awx-24-personal-read').get('/api/v2/me/').status_code == 200
        assert api(token='awx-24-personal-read').post('/api/v2/tokens/', {}).status_code == 403
        assert api(token='awx-24-expired').get('/api/v2/me/').status_code == 401
        assert api(token='awx-24-of-an-application').get('/api/v2/me/').status_code == 401
        # the archive tables stay for the record
        tables = connection.introspection.table_names()
        assert 'legacy_auth_oauth2accesstoken' in tables and 'legacy_auth_oauth2application' in tables


OLD_OAUTH_HISTORY = ('0001_initial', '0002_auto_20190406_1805', '0003_auto_20201211_1314', '0004_auto_20200902_2022', '0005_auto_20211222_2352')


def awx24_oauth_history():
    """The history of a database from AWX 24.6.1: oauth2_provider migrated, dab_oauth2_provider unknown, three own tables."""
    recorder = MigrationRecorder(connection)
    recorder.Migration.objects.filter(app__in=('oauth2_provider', 'dab_oauth2_provider')).delete()
    for name in OLD_OAUTH_HISTORY:
        recorder.record_applied('oauth2_provider', name)
    with connection.cursor() as cursor:
        for table in ('oauth2_provider_grant', 'oauth2_provider_refreshtoken', 'oauth2_provider_idtoken'):
            cursor.execute(f'DROP TABLE IF EXISTS {table}')
            cursor.execute(f'CREATE TABLE {table} (id integer PRIMARY KEY)')
    return recorder


@pytest.mark.django_db
class TestMigrateWithTheHistoryOfAwx:
    def test_plain_django_migrate_refuses_this_history(self, migrator):
        from django.core.management import call_command
        from django.core.management.commands.migrate import Command
        from django.db.migrations.exceptions import InconsistentMigrationHistory

        awx24_oauth_history()
        with pytest.raises(InconsistentMigrationHistory):
            call_command(Command(), interactive=False, verbosity=0)

    def test_check_and_plan_report_pending_without_writing(self, migrator):
        from io import StringIO

        from django.core.management import call_command

        recorder = awx24_oauth_history()
        with pytest.raises(SystemExit) as stop:
            call_command('migrate', '--check', stdout=StringIO(), stderr=StringIO())
        assert stop.value.code == 1
        out = StringIO()
        call_command('migrate', '--plan', stdout=out)
        assert 'dab_oauth2_provider.0001_initial' in out.getvalue()
        assert recorder.Migration.objects.filter(app='oauth2_provider').count() == len(OLD_OAUTH_HISTORY)
        assert 'oauth2_provider_refreshtoken' in connection.introspection.table_names()

    def test_migrate_repairs_and_finishes_and_a_second_run_does_nothing(self, migrator):
        from io import StringIO

        from django.core.management import call_command

        recorder = awx24_oauth_history()
        out = StringIO()
        call_command('migrate', interactive=False, verbosity=0, stdout=out)
        assert 'Migration history repair' in out.getvalue()
        dab = recorder.Migration.objects.filter(app='dab_oauth2_provider', name='0001_initial').values_list('id', flat=True).get()
        old = recorder.Migration.objects.filter(app='oauth2_provider', name='0001_initial').values_list('id', flat=True).get()
        assert dab < old
        again = StringIO()
        call_command('migrate', interactive=False, stdout=again)
        assert 'No migrations to apply' in again.getvalue() and 'repair' not in again.getvalue()
        call_command('migrate', '--check', stdout=StringIO(), stderr=StringIO())  # nothing pending: exit code 0
