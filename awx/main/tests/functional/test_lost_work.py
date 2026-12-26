"""Work that the web pod hands to a task pod survives a restart: inventory deletion, copies and project folders."""

import json
import os
import threading
import time
from unittest import mock

import pytest
from crum import impersonate
from django.db import connection

from awx.api.versioning import reverse
from awx.main.models import ActivityStream, Inventory, Project
from awx.main.tasks.system import cleanup_orphaned_project_folders, delete_inventory, retry_pending_inventory_deletions


@pytest.fixture
def inventory_pending_deletion(organization, admin_user):
    inventory = Inventory.objects.create(name='to-delete', organization=organization)
    with impersonate(admin_user), mock.patch('awx.main.tasks.system.delete_inventory.delay'), mock.patch.object(Inventory, 'websocket_emit_status'):
        inventory.schedule_deletion(user_id=admin_user.id)
    return inventory


@pytest.mark.django_db
def test_inventory_that_stays_pending_is_sent_again_for_the_user_that_deleted_it(inventory_pending_deletion, admin_user):
    Inventory.objects.create(name='fine', organization=inventory_pending_deletion.organization)
    with mock.patch('awx.main.tasks.system.delete_inventory.delay') as delay:
        retry_pending_inventory_deletions()
    delay.assert_called_once_with(inventory_pending_deletion.pk, admin_user.pk)


@pytest.mark.django_db
def test_nothing_is_sent_when_no_inventory_is_pending(organization):
    Inventory.objects.create(name='fine', organization=organization)
    with mock.patch('awx.main.tasks.system.delete_inventory.delay') as delay:
        retry_pending_inventory_deletions()
    delay.assert_not_called()


@pytest.mark.django_db
def test_sent_again_without_user_when_the_activity_stream_does_not_know_it(inventory_pending_deletion):
    ActivityStream.objects.filter(object1='inventory', operation='delete').delete()
    with mock.patch('awx.main.tasks.system.delete_inventory.delay') as delay:
        retry_pending_inventory_deletions()
    delay.assert_called_once_with(inventory_pending_deletion.pk, None)


@pytest.mark.django_db
def test_repeated_delete_deletes_the_inventory(inventory_pending_deletion):
    with mock.patch('awx.main.tasks.system.emit_channel_notification'):
        delete_inventory(inventory_pending_deletion.pk, None)
    assert not Inventory.objects.filter(pk=inventory_pending_deletion.pk).exists()


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='the lock is a PostgreSQL advisory lock')
def test_second_delete_does_not_run_beside_a_delete_that_is_going_on(inventory_pending_deletion):
    from ansible_base.lib.utils.db import advisory_lock
    from django.db import connections

    holding, release = threading.Event(), threading.Event()

    def delete_that_is_going_on():
        try:
            with advisory_lock(f'delete_inventory_{inventory_pending_deletion.pk}', wait=False):
                holding.set()
                release.wait(30)
        finally:
            connections.close_all()

    thread = threading.Thread(target=delete_that_is_going_on)
    thread.start()
    try:
        assert holding.wait(30)
        with mock.patch('awx.main.tasks.system.emit_channel_notification'):
            delete_inventory(inventory_pending_deletion.pk, None)
        assert Inventory.objects.filter(pk=inventory_pending_deletion.pk).exists()  # the second run did nothing
    finally:
        release.set()
        thread.join()
    with mock.patch('awx.main.tasks.system.emit_channel_notification'):
        delete_inventory(inventory_pending_deletion.pk, None)
    assert not Inventory.objects.filter(pk=inventory_pending_deletion.pk).exists()


@pytest.fixture
def projects_root(settings, tmp_path):
    settings.PROJECTS_ROOT = str(tmp_path)
    return tmp_path


def make_folder(root, name, age_days=3):
    path = root / name
    path.mkdir(parents=True)
    (path / 'site.yml').write_text('- hosts: all\n')
    old = time.time() - age_days * 86400
    os.utime(path, (old, old))
    return path


def deleted_project(organization, local_path_name='gone'):
    project = Project.objects.create(name=local_path_name, organization=organization, scm_type='git', scm_url='https://git.example.invalid/x.git')
    path = project.local_path
    pk = project.pk
    with mock.patch('awx.main.tasks.system.delete_project_files.delay'):  # the message that got lost
        project.delete()
    return pk, path


@pytest.mark.django_db
def test_folder_of_a_project_that_this_instance_deleted_is_removed(projects_root, organization):
    pk, name = deleted_project(organization)
    path = make_folder(projects_root, name)
    (projects_root / (name + '.lock')).write_text('')
    cache = make_folder(projects_root / '.__awx_cache', name)
    cleanup_orphaned_project_folders()
    assert not path.exists() and not cache.exists()
    assert not (projects_root / (name + '.lock')).exists()


@pytest.mark.django_db
def test_young_folder_stays(projects_root, organization):
    pk, name = deleted_project(organization)
    path = make_folder(projects_root, name, age_days=0)
    cleanup_orphaned_project_folders()
    assert path.exists()


@pytest.mark.django_db
def test_folder_without_record_of_a_deletion_is_only_logged(projects_root, organization, caplog):
    # a folder of a restored database, or of another instance on the same volume
    path = make_folder(projects_root, '_999__somebody-else')
    with caplog.at_level('INFO'):
        cleanup_orphaned_project_folders()
    assert path.exists()
    assert 'no record that it deleted it' in caplog.text


@pytest.mark.django_db
def test_folder_of_an_existing_project_stays_even_with_a_record_of_a_deleted_project_with_the_same_name(projects_root, organization):
    project = Project.objects.create(name='alive', organization=organization, scm_type='git', scm_url='https://git.example.invalid/x.git')
    path = make_folder(projects_root, project.local_path)
    ActivityStream.objects.create(operation='delete', object1='project', changes=json.dumps({'id': project.pk, 'local_path': project.local_path}))
    cleanup_orphaned_project_folders()
    assert path.exists()


@pytest.mark.django_db
def test_other_things_in_the_folder_are_never_touched(projects_root, organization):
    pk, name = deleted_project(organization)
    manual = make_folder(projects_root, 'playbooks')
    underscore = make_folder(projects_root, '_notaproject')
    other_instance = make_folder(projects_root, '_77__x')
    target = make_folder(projects_root.parent / (projects_root.name + '_elsewhere'), 'data')
    link = projects_root / name
    link.symlink_to(target)
    plain_file = projects_root / '_5__file'
    plain_file.write_text('x')
    cleanup_orphaned_project_folders()
    assert manual.exists() and underscore.exists() and other_instance.exists() and plain_file.exists()
    assert link.is_symlink() and target.exists()


@pytest.mark.django_db
def test_nothing_happens_without_a_projects_folder(settings, tmp_path):
    settings.PROJECTS_ROOT = str(tmp_path / 'missing')
    cleanup_orphaned_project_folders()


@pytest.fixture
def jt_to_copy(organization):
    return Inventory.objects.create(name='copy-me', organization=organization)  # an inventory is copied with its hosts and groups by a task pod


def copy_url(inventory):
    return reverse('api:inventory_copy', kwargs={'pk': inventory.pk})


@pytest.mark.django_db
@pytest.mark.real_task_pod_check
def test_copy_is_refused_with_503_and_nothing_is_created_when_no_task_pod_answers(jt_to_copy, post, admin_user):
    control = mock.Mock()
    control.control_with_reply.return_value = []
    with mock.patch('dispatcherd.control.Control', return_value=control), mock.patch('ansible_base.lib.utils.db.get_pg_notify_params', return_value={}):
        response = post(copy_url(jt_to_copy), {'name': 'the copy'}, admin_user, expect=503)
    assert 'Try again in a moment' in str(response.data['detail'])
    assert response['Retry-After'] == '5'
    assert control.control_with_reply.call_count == 2  # asked a second time before saying no
    assert all(call.kwargs['timeout'] >= 5 for call in control.control_with_reply.call_args_list)
    assert not Inventory.objects.filter(name='the copy').exists()


@pytest.mark.django_db
@pytest.mark.real_task_pod_check
def test_busy_task_pod_that_answers_the_second_time_does_not_lead_to_a_refusal(jt_to_copy, post, admin_user):
    control = mock.Mock()
    control.control_with_reply.side_effect = [[], [{}]]
    with mock.patch('dispatcherd.control.Control', return_value=control), mock.patch('ansible_base.lib.utils.db.get_pg_notify_params', return_value={}):
        post(copy_url(jt_to_copy), {'name': 'the copy'}, admin_user, expect=201)
    assert Inventory.objects.filter(name='the copy').exists()


@pytest.mark.django_db
@pytest.mark.real_task_pod_check
def test_failing_question_counts_as_no_answer(jt_to_copy, post, admin_user):
    with (
        mock.patch('dispatcherd.control.Control', side_effect=RuntimeError('broker down')),
        mock.patch('ansible_base.lib.utils.db.get_pg_notify_params', return_value={}),
    ):
        post(copy_url(jt_to_copy), {'name': 'the copy'}, admin_user, expect=503)
    assert not Inventory.objects.filter(name='the copy').exists()


@pytest.mark.django_db
def test_copy_without_related_objects_does_not_ask_the_task_pod(job_template, post, admin_user):
    with mock.patch('awx.api.generics.task_pod_is_listening') as asked:
        post(reverse('api:job_template_copy', kwargs={'pk': job_template.pk}), {'name': 'plain copy'}, admin_user, expect=201)
    asked.assert_not_called()


@pytest.mark.django_db
def test_message_that_cannot_be_sent_after_the_commit_is_logged(django_capture_on_commit_callbacks, caplog):
    from awx.api.generics import trigger_delayed_deep_copy

    with mock.patch('awx.main.tasks.system.deep_copy_model_obj.delay', side_effect=RuntimeError('broker down')):
        with django_capture_on_commit_callbacks(execute=True):
            trigger_delayed_deep_copy('awx.main.models', 'JobTemplate', 1, 2, 3)
    assert 'the copy stays incomplete' in caplog.text


def start_responder(queue):
    """A task pod stand-in on a connection of its own: listens on the queue and answers the 'alive' control message."""
    import psycopg
    from ansible_base.lib.utils.db import get_pg_notify_params

    ready, stop = threading.Event(), threading.Event()

    def listen():
        with psycopg.connect(**get_pg_notify_params(), autocommit=True) as conn:
            conn.execute(f'LISTEN "{queue}"')
            ready.set()
            while not stop.is_set():
                for notice in list(conn.notifies(timeout=0.5, stop_after=1)):  # answer after the iteration, not inside it
                    message = json.loads(notice.payload)
                    if message.get('control') == 'alive' and message.get('reply_to'):
                        conn.execute('SELECT pg_notify(%s, %s)', [message['reply_to'], json.dumps({'node_id': queue})])

    thread = threading.Thread(target=listen)
    thread.start()
    assert ready.wait(10)
    return stop, thread


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='NOTIFY and LISTEN of PostgreSQL')
@pytest.mark.real_task_pod_check
def test_question_is_answered_while_the_request_transaction_is_open():
    from django.db import transaction

    from awx.main.dispatch import task_pod_is_listening

    stop, thread = start_responder('node-for-the-question')
    try:
        with transaction.atomic():  # a web request is one transaction (ATOMIC_REQUESTS)
            assert connection.in_atomic_block
            started = time.time()
            assert task_pod_is_listening('node-for-the-question', timeout=4, attempts=1) is True
            assert time.time() - started < 9
    finally:
        stop.set()
        thread.join()
