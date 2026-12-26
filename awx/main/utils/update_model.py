from django.db import connection, transaction, DatabaseError, InterfaceError, OperationalError
from django.core.exceptions import ObjectDoesNotExist

import logging
import time

from awx.main.tasks.signals import signal_callback

logger = logging.getLogger('awx.main.tasks.utils')


def drop_broken_connection():
    """Close the connection if it broke, so that the next query opens a new one.

    Django keeps using a connection that broke during an outage; the dispatcher does this before
    each task, but a job runs for a long time. A transaction in progress is left alone.
    """
    if not connection.in_atomic_block:
        connection.close_if_unusable_or_obsolete()


def without_nul(value):
    """PostgreSQL cannot store a NUL character in text or JSON; it is removed so the update does not fail on it."""
    if isinstance(value, str):
        return value.replace('\x00', '')
    if isinstance(value, dict):
        return {without_nul(k): without_nul(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(without_nul(v) for v in value)
    return value


def update_model(model, pk, _attempt=0, _max_attempts=5, select_for_update=False, **updates):
    """Reload the model instance from the database and update the
    given fields.

    On a temporary database error (lost connection, deadlock, database restarting) the update is retried every
    5 seconds, up to _max_attempts times. Another error, such as data the database refuses, is raised at once:
    waiting would not change it.
    """
    updates = {field: without_nul(value) for field, value in updates.items()}
    while True:
        try:
            with transaction.atomic():
                # Retrieve the model instance.
                if select_for_update:
                    instance = model.objects.select_for_update().get(pk=pk)
                else:
                    instance = model.objects.get(pk=pk)

                # Update the appropriate fields and save the model
                # instance, then return the new instance.
                if updates:
                    update_fields = ['modified']
                    for field, value in updates.items():
                        setattr(instance, field, value)
                        update_fields.append(field)
                        if field == 'status':
                            update_fields.append('failed')
                    instance.save(update_fields=update_fields)
                return instance
        except ObjectDoesNotExist:
            return None
        except (OperationalError, InterfaceError) as e:
            # Log out the error to the debug logger.
            logger.debug('Database error updating %s, retrying in 5 seconds (retry #%d): %s', model._meta.object_name, _attempt + 1, e)

            # Attempt to retry the update, assuming we haven't already
            # tried too many times.
            if _attempt >= _max_attempts:
                logger.warning(f'Failed to update {model._meta.object_name} pk={pk} after {_attempt} retries.')
                raise
            for i in range(5):
                time.sleep(1)
                if signal_callback():
                    raise RuntimeError(f'Could not fetch {pk} because of receiving abort signal')
            # A connection that broke during an outage stays broken after the database is back.
            # Drop it so the retry opens a new one (same as the dispatcher does before each task).
            drop_broken_connection()
            _attempt += 1


def wait_for_database(tolerance_seconds, interval=5):
    """Block until a new database connection works, for at most tolerance_seconds.

    Returns True when the database answers, False when it is still unreachable.
    Raises RuntimeError when an abort signal arrives while waiting.
    """
    deadline = time.monotonic() + tolerance_seconds
    while True:
        try:
            drop_broken_connection()
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
            return True
        except (DatabaseError, InterfaceError) as e:
            logger.debug('Database still unavailable: %s', e)
        if time.monotonic() >= deadline:
            return False
        for i in range(interval):
            time.sleep(1)
            if signal_callback():
                raise RuntimeError('Stopped waiting for the database because of receiving abort signal')
