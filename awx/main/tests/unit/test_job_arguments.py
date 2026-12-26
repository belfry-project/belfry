"""Values that a user can set end up in command lines and are not read as options, nor split into more arguments."""

import shlex
from unittest import mock

import pytest

from awx.main.models import AdHocCommand, Inventory, InventorySource, InventoryUpdate, SystemJob
from awx.main.tasks import jobs


def runner_reads(private_data_dir, name='args'):
    """The words the runner makes of the file, like ansible-runner does (shlex.split)."""
    with open(f'{private_data_dir}/{name}') as f:
        return shlex.split(f.read())


@pytest.fixture
def private_data_dir(tmp_path):
    for sub in ('env', 'inventory', 'project', 'artifacts'):
        (tmp_path / sub).mkdir()
    return str(tmp_path)


class TestInventoryUpdate:
    def build(self, private_data_dir, **fields):
        update = InventoryUpdate(pk=1, inventory_source=InventorySource(pk=1, inventory=Inventory(pk=1)), inventory=Inventory(pk=1), **fields)
        task = jobs.RunInventoryUpdate()
        task.instance = update
        with mock.patch.object(jobs.RunInventoryUpdate, 'pseudo_build_inventory', return_value='inventory/x.yml'):
            return task, task.build_args(update, private_data_dir, {})

    @pytest.mark.parametrize(
        'limit',
        ['all --playbook-dir /elsewhere -i /other', "it's", '--version', 'web1:web2', '!dbs', '~web[0-9]+', 'a b "c" $HOME `id`', '-x'],
    )
    def test_the_file_gives_back_the_arguments_that_were_built(self, private_data_dir, limit):
        task, args = self.build(private_data_dir, limit=limit)
        task.write_args_file(private_data_dir, args)
        assert runner_reads(private_data_dir) == args
        assert [a for a in args if a.startswith('--limit=')] == ['--limit=' + limit]

    def test_a_limit_that_looks_like_arguments_adds_none(self, private_data_dir):
        task, args = self.build(private_data_dir, limit='all --playbook-dir /elsewhere -i /other')
        task.write_args_file(private_data_dir, args)
        words = runner_reads(private_data_dir)
        assert words.count('--playbook-dir') == 1 and words.count('-i') == 1


class TestSystemJob:
    def test_a_value_with_spaces_stays_one_argument(self, private_data_dir):
        job = SystemJob(pk=1, job_type='cleanup_jobs', extra_vars='{"days": "60 --dry-run", "batch_size": "5; id"}')
        task = jobs.RunSystemJob()
        args = task.build_args(job, private_data_dir, {})
        task.write_args_file(private_data_dir, args)
        words = runner_reads(private_data_dir)
        assert words == args and '--dry-run' not in words


class TestAdHoc:
    def test_a_limit_with_a_dash_in_front_is_refused(self, private_data_dir):
        command = AdHocCommand(pk=1, limit='--connection=local', inventory=Inventory(pk=1))
        command.credential = None
        with pytest.raises(ValueError):
            jobs.RunAdHocCommand().build_args(command, private_data_dir, {})

    def test_a_normal_limit_is_one_word(self, private_data_dir):
        command = AdHocCommand(pk=1, limit='web*:!web9', inventory=Inventory(pk=1))
        command.credential = None
        assert jobs.RunAdHocCommand().build_args(command, private_data_dir, {})[-1] == 'web*:!web9'


@pytest.mark.parametrize(
    'value, expected',
    [
        ('-x', True),
        ('  --upload-pack=x', True),
        ('main', False),
        ('feature/a-b', False),
        ('+refs/heads/*:refs/remotes/origin/*', False),
        ('', False),
        (None, False),
    ],
)
def test_starts_with_dash(value, expected):
    from awx.main.validators import starts_with_dash

    assert starts_with_dash(value) is expected
