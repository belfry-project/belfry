from django.core.management.commands.migrate import Command as MigrateCommand
from django.db import connections

from awx.main.utils import migration_history


class Command(MigrateCommand):
    """`migrate` that first repairs the migration history of databases that came from AWX (see awx.main.utils.migration_history).

    Django checks the history before it does anything, so the repair has to come before it. `--check` and `--plan` never write: they
    report as if the repair had been done, so they say "pending" and do not fail.
    """

    def handle(self, *args, **options):
        connection = connections[options['database']]
        if migration_history.needs_repair(connection):
            if options.get('check_unapplied') or options.get('plan'):
                self.stdout.write('The migration history of the OAuth2 provider is from AWX and is repaired by the next "migrate".')
                with migration_history.hidden_legacy_history():
                    return super().handle(*args, **options)
            migration_history.repair(connection, write=self.stdout.write)
        return super().handle(*args, **options)
