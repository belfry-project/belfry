import fcntl
import os
import subprocess
import sys

import pytest
from django.db import connection

from awx.main.tasks import jobs

HOLDER = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
fcntl.lockf(fd, fcntl.LOCK_EX)
print('locked', flush=True)
sys.stdin.read()
"""


@pytest.fixture
def projects_root(tmp_path, settings):
    settings.PROJECTS_ROOT = str(tmp_path)
    return tmp_path


@pytest.fixture
def project_with_lock_held(projects_root, project):
    """The lock of the project is held by another process, like another project update does."""
    project.local_path = 'locked_project'
    project.save()
    lock_path = project.get_lock_file()
    holder = subprocess.Popen([sys.executable, '-I', '-c', HOLDER, lock_path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == 'locked'
    yield project
    holder.stdin.close()
    holder.wait(timeout=10)
    holder.stdout.close()


def lock_is_held_elsewhere(project):
    fd = os.open(project.get_lock_file(), os.O_RDWR)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def open_files():
    return len(os.listdir('/proc/self/fd'))


@pytest.mark.django_db
def test_canceled_while_waiting_for_the_lock(project_with_lock_held):
    project = project_with_lock_held
    update = project.create_project_update(_eager_fields=dict(status='running', cancel_flag=True))
    task = jobs.RunProjectUpdate()
    task.instance = update
    before = open_files()

    assert task.acquire_lock(project, update.id) is False

    assert task.lock_fd is None
    assert open_files() == before  # the file of the lock is closed
    task.release_lock(project)  # nothing to release, no error
    assert lock_is_held_elsewhere(project)


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='the start of an update makes event partitions, which needs PostgreSQL')
def test_update_canceled_while_waiting_does_not_touch_the_project_or_its_cache(project_with_lock_held, tmp_path):
    project = project_with_lock_held
    update = project.create_project_update(_eager_fields=dict(status='running', cancel_flag=True, launch_type='manual'))
    cache_path = update.get_cache_path()
    stage_path = os.path.join(cache_path, 'stage')
    os.makedirs(stage_path)  # the update that holds the lock is working here
    (open(os.path.join(stage_path, 'other-update'), 'w')).close()
    task = jobs.RunProjectUpdate()
    task.instance = update

    task.pre_run_hook(update, str(tmp_path / 'pdd'))
    task.post_run_hook(update, 'canceled')

    assert not os.path.exists(project.get_project_path(check_if_exists=False))
    assert os.path.exists(os.path.join(stage_path, 'other-update'))
    assert lock_is_held_elsewhere(project)


@pytest.mark.django_db
def test_job_canceled_while_waiting_for_the_lock_does_not_sync(project_with_lock_held, tmp_path, job_template):
    project = project_with_lock_held
    job = job_template.create_unified_job()
    job.cancel_flag = True
    job.save(update_fields=['cancel_flag'])
    task = jobs.RunJob()
    task.instance = job
    task.get_sync_needs = lambda *args, **kwargs: pytest.fail('the project must not be looked at without the lock')

    assert task.sync_and_copy(project, str(tmp_path / 'pdd')) is None
    assert task.lock_fd is None
    assert not os.path.exists(project.get_project_path(check_if_exists=False))
    assert lock_is_held_elsewhere(project)
