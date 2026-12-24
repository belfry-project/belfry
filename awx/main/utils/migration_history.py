"""Repair of the migration history of databases that came from AWX 24.6.1 (also through Belfry 1.0 to 1.3).

AWX recorded the migrations of the app `oauth2_provider` while its swappable models lived in `main` (`main.OAuth2AccessToken`,
`main.OAuth2Application`). Belfry's swappable models live in `dab_oauth2_provider`, so the migrations of `oauth2_provider` now
depend on `dab_oauth2_provider.0001_initial`, which has never been applied in such a database. Django refuses to run
(`InconsistentMigrationHistory`) before it does anything.

The repair makes the database look like one on which the migrations ran in the right order: it forgets that `oauth2_provider` was
migrated and drops the three tables that app itself owned in AWX (grants, refresh tokens and ID tokens; the application and access
token tables are `main_oauth2*`, which are not touched here: main migration 0204 archives them and 0214 imports the personal tokens).
`migrate` then applies the migrations of both apps again, in order, which creates no table (all five models are swapped to
`dab_oauth2_provider`). Refresh tokens and grants of AWX are not carried over (see the notes of the token import).
"""

import contextlib
import logging
from unittest import mock

from django.db import transaction
from django.db.migrations.recorder import MigrationRecorder

logger = logging.getLogger('awx.main.migrations')

LEGACY_APP = 'oauth2_provider'
NEW_APP = 'dab_oauth2_provider'
# Tables the app `oauth2_provider` created itself in AWX 24.6.1 (its Application and AccessToken are `main_oauth2*`)
LEGACY_TABLES = ('oauth2_provider_grant', 'oauth2_provider_refreshtoken', 'oauth2_provider_idtoken')
LOCK_ID = 7_121_000_214  # transaction level advisory lock, so that two migrate runs (two pods) do not repair at the same time


def _applied_apps(connection):
    """The apps that have rows in django_migrations. Empty when the table does not exist yet (a new database)."""
    if MigrationRecorder.Migration._meta.db_table not in connection.introspection.table_names():
        return set()
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT DISTINCT app FROM {connection.ops.quote_name(MigrationRecorder.Migration._meta.db_table)}')
        return {row[0] for row in cursor.fetchall()}


def needs_repair(connection):
    """True if the history says `oauth2_provider` was migrated and `dab_oauth2_provider` never was."""
    apps = _applied_apps(connection)
    return LEGACY_APP in apps and NEW_APP not in apps


def repair(connection, write=print):
    """Forget the old history of `oauth2_provider` and drop its own tables. One transaction; does nothing if it is not needed (any more)."""
    with transaction.atomic(using=connection.alias):
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK_ID])
        if not needs_repair(connection):  # checked again under the lock: another run did it
            return False
        quote = connection.ops.quote_name
        existing = set(connection.introspection.table_names())
        with connection.cursor() as cursor:
            for table in LEGACY_TABLES:
                if table in existing:
                    cursor.execute(f'SELECT COUNT(*) FROM {quote(table)}')
                    rows = cursor.fetchone()[0]
                    cursor.execute(f'DROP TABLE {quote(table)} CASCADE' if connection.vendor == 'postgresql' else f'DROP TABLE {quote(table)}')
                    write(f'Migration history repair: dropped {table} ({rows} rows, not carried over)')
            cursor.execute(f'DELETE FROM {quote(MigrationRecorder.Migration._meta.db_table)} WHERE app = %s', [LEGACY_APP])
            write(f'Migration history repair: {cursor.rowcount} entries of {LEGACY_APP} removed, they are applied again in the right order')
    return True


@contextlib.contextmanager
def hidden_legacy_history():
    """For --check and --plan, which must not write: let the loader not see the entries that the repair would remove."""
    original = MigrationRecorder.applied_migrations

    def applied(self):
        return {key: value for key, value in original(self).items() if key[0] != LEGACY_APP}

    with mock.patch.object(MigrationRecorder, 'applied_migrations', applied):
        yield
