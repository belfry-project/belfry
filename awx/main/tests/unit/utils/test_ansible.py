import os
import os.path

from unittest import mock

import pytest

from awx.main.tests import data
from awx.main.models.projects import MAX_INVENTORY_LISTING, Project
from awx.main.utils.ansible import could_be_playbook, could_be_inventory

DATA = os.path.join(os.path.dirname(data.__file__), 'ansible_utils')


@pytest.mark.parametrize('filename', os.listdir(os.path.join(DATA, 'playbooks', 'valid')))
def test_could_be_playbook(filename):
    path = os.path.join(DATA, 'playbooks', 'valid')
    assert could_be_playbook(DATA, path, filename).endswith(filename)


@pytest.mark.parametrize('filename', os.listdir(os.path.join(DATA, 'playbooks', 'invalid')))
def test_is_not_playbook(filename):
    path = os.path.join(DATA, 'playbooks', 'invalid')
    assert could_be_playbook(DATA, path, filename) is None


@pytest.mark.parametrize('filename', os.listdir(os.path.join(DATA, 'inventories', 'valid')))
def test_could_be_inventory(filename):
    path = os.path.join(DATA, 'inventories', 'valid')
    assert could_be_inventory(DATA, path, filename).endswith(filename)


@pytest.mark.parametrize('filename', os.listdir(os.path.join(DATA, 'inventories', 'invalid')))
def test_is_not_inventory(filename):
    path = os.path.join(DATA, 'inventories', 'invalid')
    assert could_be_inventory(DATA, path, filename) is None


def test_inventory_link_outside_project(tmp_path):
    outside = tmp_path / 'outside.yml'
    outside.write_text('plugin: aws_ec2\n')
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'link.yml').symlink_to(outside)
    (project / 'inside.yml').write_text('plugin: aws_ec2\n')
    (project / 'inside_link.yml').symlink_to(project / 'inside.yml')
    assert could_be_inventory(str(project), str(project), 'link.yml') is None
    assert could_be_inventory(str(project), str(project), 'inside_link.yml') == 'inside_link.yml'


def test_inventory_groups_with_names_of_other_yaml_files(tmp_path):
    (tmp_path / 'site.yml').write_text('services:\n  hosts:\n    web1:\njobs:\n  hosts:\n    job1:\n')
    assert could_be_inventory(str(tmp_path), str(tmp_path), 'site.yml') == 'site.yml'


def test_inventory_executable_yaml(tmp_path):
    script = tmp_path / 'dynamic.yml'
    script.write_text('#!/usr/bin/env python3\nprint({})\n')
    assert could_be_inventory(str(tmp_path), str(tmp_path), 'dynamic.yml') is None
    script.chmod(0o755)
    assert could_be_inventory(str(tmp_path), str(tmp_path), 'dynamic.yml') == 'dynamic.yml'


def test_inventory_unreadable_yaml(tmp_path):
    (tmp_path / 'binary.yml').write_bytes(b'plugin\x00\xff\xfe: x\nall:\n')
    assert could_be_inventory(str(tmp_path), str(tmp_path), 'binary.yml') is None
    (tmp_path / 'broken.yml').symlink_to(tmp_path / 'missing.yml')
    assert could_be_inventory(str(tmp_path), str(tmp_path), 'broken.yml') is None


def test_project_inventories_cap(tmp_path):
    for i in range(MAX_INVENTORY_LISTING + 20):
        (tmp_path / f'inv{i:03}.yml').write_text('plugin: aws_ec2\n')
    with mock.patch.object(Project, 'get_project_path', return_value=str(tmp_path)):
        assert len(Project().inventories) == MAX_INVENTORY_LISTING
