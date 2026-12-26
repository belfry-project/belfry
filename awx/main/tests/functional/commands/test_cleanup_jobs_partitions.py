import datetime

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils.timezone import now

from awx.main.models import AdHocCommand, Job, InventoryUpdate, ProjectUpdate, SystemJob
from awx.main.utils.common import create_partition, unified_job_class_to_event_table_name


def partitions(table):
    with connection.cursor() as cursor:
        cursor.execute("SELECT inhrelid::regclass::text FROM pg_catalog.pg_inherits WHERE inhparent = %s::regclass", [table])
        return {row[0] for row in cursor.fetchall()}


def make_job(kind, objs, created):
    if kind is Job:
        job = objs['job_template'].create_unified_job()
    elif kind is ProjectUpdate:
        job = objs['project'].create_unified_job()
    elif kind is InventoryUpdate:
        job = objs['inventory_source'].create_unified_job()
    elif kind is AdHocCommand:
        job = AdHocCommand.objects.create(inventory=objs['inventory'], module_name='ping')
    else:
        job = objs['system_job_template'].create_unified_job()
    kind.objects.filter(pk=job.pk).update(created=created, status='successful')
    return job


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='event partitions need PostgreSQL')
@pytest.mark.parametrize('kind', [Job, ProjectUpdate, InventoryUpdate, AdHocCommand, SystemJob])
def test_cutoff_hour_partition_is_kept_until_it_is_fully_older_than_cutoff(kind, job_template, project, inventory, inventory_source, system_job_template):
    objs = dict(job_template=job_template, project=project, inventory=inventory, inventory_source=inventory_source, system_job_template=system_job_template)
    table = unified_job_class_to_event_table_name(kind)
    days = 2
    cutoff = now() - datetime.timedelta(days=days)
    # a job that is kept, because it was created after the cut-off, but in the same hour as the cut-off
    kept_created = cutoff + datetime.timedelta(seconds=30)
    hour = cutoff.replace(minute=0, second=0, microsecond=0)
    if kept_created.hour != cutoff.hour:
        pytest.skip('too close to the edge of the hour')
    kept = make_job(kind, objs, kept_created)
    create_partition(table, start=hour)
    kept_partition = f'{table}_{hour.strftime("%Y%m%d_%H")}'
    # an older hour with nothing in it: still removed
    old_hour = hour - datetime.timedelta(hours=5)
    create_partition(table, start=old_hour)
    old_partition = f'{table}_{old_hour.strftime("%Y%m%d_%H")}'
    assert {kept_partition, old_partition} <= partitions(table)

    call_command('cleanup_jobs', days=days, verbosity=0)

    assert kind.objects.filter(pk=kept.pk).exists()
    assert kept_partition in partitions(table), 'events of a job that is kept were dropped'
    assert old_partition not in partitions(table)
