"""Tests for the git tasks of awx/playbooks/project_update.yml.

The git block of the real playbook is run with ansible-playbook against local repositories (a "remote" that the tests change
and the project directory that is updated from it).
"""

import json
import os
import shutil
import subprocess

import pytest
import yaml

PLAYBOOK = os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', 'playbooks', 'project_update.yml')

pytestmark = pytest.mark.skipif(shutil.which('ansible-playbook') is None or shutil.which('git') is None, reason='ansible-playbook or git is not installed')

GIT_ENV = dict(
    GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com', GIT_CONFIG_GLOBAL='/dev/null'
)


def git(cwd, *args):
    result = subprocess.run(['git', *args], cwd=str(cwd), capture_output=True, text=True, env=dict(os.environ, **GIT_ENV))
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def git_block():
    with open(PLAYBOOK) as f:
        plays = yaml.safe_load(f)
    for play in plays:
        for task in play.get('tasks', []):
            if task.get('name') == 'Update project using git':
                return task
    raise AssertionError('git block not found')


class Remote:
    """A repository that plays the remote, and a project directory that is updated from it."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.work = tmp_path / 'work'
        self.bare = tmp_path / 'remote.git'
        self.project = tmp_path / 'project'
        self.project.mkdir()
        self.work.mkdir()
        git(self.work, 'init', '-q', '-b', 'main')
        self.commit('one')
        git(self.work, 'clone', '-q', '--bare', '.', str(self.bare))
        git(self.work, 'remote', 'add', 'origin', str(self.bare))

    def commit(self, text, branch=None):
        if branch:
            git(self.work, 'checkout', '-q', branch)
        (self.work / 'file').write_text(text)
        git(self.work, 'add', 'file')
        git(self.work, 'commit', '-q', '-m', text)
        return git(self.work, 'rev-parse', 'HEAD')

    def push(self, *refs, force=False):
        git(self.work, 'push', '-q', *(['--force'] if force else []), 'origin', *refs)

    def update(self, scm_branch, clean=True, strict=True, refspec='+refs/heads/*:refs/remotes/origin/*'):
        extra = {
            'projects_root': str(self.tmp),
            'local_path': 'project',
            'project_path': str(self.project),
            'scm_url': 'file://' + str(self.bare),
            'scm_branch': scm_branch,
            'scm_clean': clean,
            'scm_strict_ref': strict,
        }
        if refspec:
            extra['scm_refspec'] = refspec
        playbook = self.tmp / 'play.yml'
        playbook.write_text(yaml.safe_dump([{'hosts': 'localhost', 'connection': 'local', 'gather_facts': False, 'tasks': [git_block()]}]))
        extra_file = self.tmp / 'extra.json'
        extra_file.write_text(json.dumps(extra))
        env = dict(
            os.environ,
            ANSIBLE_HOME=str(self.tmp / 'ah'),
            ANSIBLE_LOCAL_TEMP=str(self.tmp / 'ah' / 'tmp'),
            ANSIBLE_REMOTE_TEMP=str(self.tmp / 'ah' / 'rtmp'),
            ANSIBLE_NOCOLOR='1',
            ANSIBLE_LOCALHOST_WARNING='False',
            ANSIBLE_INVENTORY_UNPARSED_WARNING='False',
            **GIT_ENV,
        )
        proc = subprocess.run(
            ['ansible-playbook', '-i', 'localhost,', str(playbook), '-e', '@' + str(extra_file)], capture_output=True, text=True, env=env, cwd=str(self.tmp)
        )
        return proc.returncode, proc.stdout + proc.stderr

    def head(self):
        return git(self.project, 'rev-parse', 'HEAD')


@pytest.fixture
def remote(tmp_path):
    return Remote(tmp_path)


def test_update_follows_branch_and_force_push(remote):
    first = git(remote.work, 'rev-parse', 'HEAD')
    remote.push('main')
    assert remote.update('main')[0] == 0
    assert remote.head() == first
    second = remote.commit('two')
    remote.push('main')
    assert remote.update('main')[0] == 0 and remote.head() == second
    # force push to a different history
    git(remote.work, 'reset', '-q', '--hard', first)
    third = remote.commit('three')
    remote.push('main', force=True)
    assert remote.update('main')[0] == 0 and remote.head() == third


def test_deleted_branch_fails_with_message(remote):
    remote.commit('feature one', branch=None)
    git(remote.work, 'branch', 'feature')
    remote.push('main', 'feature')
    assert remote.update('feature')[0] == 0
    old = remote.head()
    git(remote.bare, 'branch', '-D', 'feature')
    rc, output = remote.update('feature')
    assert rc != 0
    assert 'feature no longer exists in the remote repository' in output
    assert remote.head() == old  # the project directory was not changed
    # the same update that only moves to a known revision does not need the branch
    assert remote.update('feature', strict=False)[0] == 0
    # the default branch still works
    assert remote.update('main')[0] == 0


def test_deleted_tag_fails_and_moved_tag_is_followed(remote):
    first = git(remote.work, 'rev-parse', 'HEAD')
    git(remote.work, 'tag', 'v1')
    remote.push('main', 'v1')
    assert remote.update('v1')[0] == 0 and remote.head() == first
    second = remote.commit('two')
    git(remote.work, 'tag', '-f', 'v1')
    remote.push('main', 'refs/tags/v1', force=True)
    assert remote.update('v1', clean=True)[0] == 0 and remote.head() == second
    git(remote.bare, 'tag', '-d', 'v1')
    rc, output = remote.update('v1')
    assert rc != 0 and 'v1' in output and 'remote repository' in output
    assert remote.head() == second


def test_commit_ids(remote):
    first = git(remote.work, 'rev-parse', 'HEAD')
    remote.push('main')
    assert remote.update('main')[0] == 0
    second = remote.commit('two')
    remote.push('main')
    assert remote.update('main')[0] == 0
    # full and short commit ids that are part of a branch
    assert remote.update(first)[0] == 0 and remote.head() == first
    assert remote.update(second[:8])[0] == 0 and remote.head() == second
    # the history is replaced: the commit is not at the remote any more
    git(remote.work, 'reset', '-q', '--hard', first)
    third = remote.commit('three')
    remote.push('main', force=True)
    rc, output = remote.update(second)
    assert rc != 0 and 'no longer exists in the remote repository' in output
    rc, output = remote.update(second[:8])
    assert rc != 0
    # a job that moves to the revision of an earlier update does not need it to be at the remote
    assert remote.update(second, strict=False)[0] == 0 and remote.head() == second
    assert remote.update(third)[0] == 0 and remote.head() == third


def test_head_and_new_branches(remote):
    remote.push('main')
    assert remote.update('HEAD')[0] == 0
    git(remote.work, 'checkout', '-q', '-b', 'later')
    later = remote.commit('later')
    remote.push('later')
    assert remote.update('later')[0] == 0 and remote.head() == later


def test_refspec_for_other_references(remote):
    remote.push('main')
    git(remote.work, 'checkout', '-q', '-b', 'topic')
    topic = remote.commit('topic')
    git(remote.work, 'push', '-q', 'origin', 'topic:refs/pull/1/head')
    refspec = '+refs/pull/*:refs/remotes/origin/pr/*'
    assert remote.update('pr/1/head', refspec=refspec)[0] == 0 and remote.head() == topic
    assert remote.update(topic, refspec=refspec)[0] == 0
    git(remote.bare, 'update-ref', '-d', 'refs/pull/1/head')
    rc, output = remote.update('pr/1/head', refspec=refspec)
    assert rc != 0


def test_refspec_into_heads(remote):
    remote.push('main')
    git(remote.work, 'checkout', '-q', '-b', 'topic')
    topic = remote.commit('topic')
    git(remote.work, 'push', '-q', 'origin', 'topic:refs/pull/1/head')
    refspec = '+refs/pull/*:refs/heads/pull/*'
    assert remote.update('pull/1/head', refspec=refspec)[0] == 0 and remote.head() == topic
