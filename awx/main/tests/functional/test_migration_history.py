"""Databases from AWX 24.6.1 record the migrations of oauth2_provider before dab_oauth2_provider exists: `migrate` repairs that first."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from awx.main.utils import migration_history as history

LEGACY = [
    '0001_initial',
    '0002_auto_20190406_1805',
    '0003_auto_20201211_1314',
    '0004_auto_20200902_2022',
    '0005_auto_20211222_2352',
]
TABLES = history.LEGACY_TABLES

pytestmark = pytest.mark.django_db


def ensure_history_table():
    """The test database is built without migrations, so the table of the history is created here (the recorder cannot inside a test)."""
    if 'django_migrations' not in connection.introspection.table_names():
        with connection.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE django_migrations (id integer PRIMARY KEY AUTOINCREMENT, app varchar(255) NOT NULL, name varchar(255) NOT NULL, applied datetime NOT NULL)'
            )


@pytest.fixture
def awx24_history():
    """What the database of AWX 24.6.1 has: the old entries, the three tables, and no entry of dab_oauth2_provider."""
    ensure_history_table()
    recorder = MigrationRecorder(connection)
    recorder.Migration.objects.filter(app__in=(history.LEGACY_APP, history.NEW_APP)).delete()
    for name in LEGACY:
        recorder.record_applied(history.LEGACY_APP, name)
    with connection.cursor() as cursor:
        for table in TABLES:
            cursor.execute(f'DROP TABLE IF EXISTS {table}')
            cursor.execute(f'CREATE TABLE {table} (id integer PRIMARY KEY, note text)')
            cursor.execute(f"INSERT INTO {table} VALUES (1, 'x')")
    yield recorder


def entries(app):
    return MigrationRecorder.Migration.objects.filter(app=app).count()


def tables():
    return set(connection.introspection.table_names())


class TestRepair:
    def test_not_needed_on_a_normal_database(self, db):
        ensure_history_table()
        MigrationRecorder.Migration.objects.filter(app=history.LEGACY_APP).delete()
        assert not history.needs_repair(connection)
        assert history.repair(connection, write=lambda _m: None) is False

    def test_not_needed_without_the_history_table(self):
        class Fake:
            class introspection:
                @staticmethod
                def table_names():
                    return []

        assert not history.needs_repair(Fake)

    def test_needed_for_a_database_of_awx(self, awx24_history):
        assert history.needs_repair(connection)

    def test_repair_forgets_the_old_entries_and_drops_the_own_tables(self, awx24_history):
        messages = []
        assert history.repair(connection, write=messages.append) is True
        assert entries(history.LEGACY_APP) == 0 and entries(history.NEW_APP) == 0
        assert not (set(TABLES) & tables())
        assert any('oauth2_provider_refreshtoken (1 rows' in m for m in messages)

    def test_repair_never_touches_the_token_tables_of_main(self, awx24_history):
        with connection.cursor() as cursor:
            cursor.execute('CREATE TABLE main_oauth2accesstoken (id integer PRIMARY KEY)')
            cursor.execute('INSERT INTO main_oauth2accesstoken VALUES (7)')
        history.repair(connection, write=lambda _m: None)
        with connection.cursor() as cursor:
            cursor.execute('SELECT id FROM main_oauth2accesstoken')
            assert cursor.fetchall() == [(7,)]

    def test_repair_twice_does_nothing_the_second_time(self, awx24_history):
        assert history.repair(connection, write=lambda _m: None) is True
        assert history.repair(connection, write=lambda _m: None) is False

    def test_a_database_that_has_the_new_app_is_left_alone(self, awx24_history):
        awx24_history.record_applied(history.NEW_APP, '0001_initial')
        assert not history.needs_repair(connection)
        assert history.repair(connection, write=lambda _m: None) is False
        assert entries(history.LEGACY_APP) == len(LEGACY) and set(TABLES) <= tables()

    def test_missing_tables_are_fine(self, awx24_history):
        with connection.cursor() as cursor:
            cursor.execute(f'DROP TABLE {TABLES[0]}')
        assert history.repair(connection, write=lambda _m: None) is True
        assert entries(history.LEGACY_APP) == 0


class TestMigrateCommand:
    def run(self, *args):
        out = StringIO()
        call_command('migrate', *args, stdout=out, stderr=StringIO(), interactive=False)
        return out.getvalue()

    def test_the_command_is_ours(self):
        from django.core.management import get_commands, load_command_class

        assert get_commands()['migrate'] == 'awx.main'
        assert load_command_class('awx.main', 'migrate').__class__.__module__ == 'awx.main.management.commands.migrate'
