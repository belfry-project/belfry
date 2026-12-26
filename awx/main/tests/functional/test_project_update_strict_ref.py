from unittest import mock

import pytest

from awx.main.tasks import jobs
from awx.main.utils.licensing import Licenser


class Task(jobs.RunProjectUpdate):
    written = None

    def _write_extra_vars_file(self, private_data_dir, extra_vars, *args):
        self.written = extra_vars


def extra_vars(project_update, tmp_path):
    task = Task()
    task.instance = project_update
    with mock.patch.object(Licenser, 'validate', lambda *args, **kwargs: {}):
        task.build_extra_vars_file(project_update, str(tmp_path))
    return task.written


@pytest.mark.django_db
@pytest.mark.parametrize(
    'job_type, branch, expected',
    [
        ('check', None, True),  # a project update
        ('check', 'other', True),
        ('run', 'other', True),  # a branch chosen at launch
        ('run', None, False),  # a job only moves to the revision of the last update
    ],
)
def test_ref_must_exist_at_remote_except_when_moving_to_known_revision(project, tmp_path, job_type, branch, expected):
    project.scm_type = 'git'
    project.scm_branch = 'main'
    project.scm_revision = '1234567890123456789012345678901234567890'
    project.save()
    update = project.create_project_update(_eager_fields=dict(job_type=job_type, scm_branch=branch or project.scm_branch))
    assert extra_vars(update, tmp_path)['scm_strict_ref'] is expected
