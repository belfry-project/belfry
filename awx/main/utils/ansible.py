# Copyright (c) 2017 Ansible by Red Hat
# All Rights Reserved.

# Python
import re
import os
import logging
from configparser import ConfigParser

# Django
from django.utils.encoding import smart_str

logger = logging.getLogger('awx.main.utils.ansible')


__all__ = ['skip_directory', 'could_be_playbook', 'could_be_inventory']


valid_playbook_re = re.compile(r'^\s*?-?\s*?(?:hosts|(ansible\.builtin\.)?include|(ansible\.builtin\.)?import_playbook):\s*?.*?$')
valid_inventory_re = re.compile(r'^[a-zA-Z0-9_.=\[\]]')
yaml_key_re = re.compile(r'''^(\s*)["']?([A-Za-z0-9_.\-]+)["']?\s*:(\s|$)''')

# Only read the start of a YAML file, to keep project listings cheap.
YAML_INVENTORY_READ_BYTES = 8192
# Top level keys that are typical for an inventory file or a plugin configuration.
YAML_INVENTORY_TOP_KEYS = frozenset(['plugin', 'all', 'ungrouped'])


def skip_directory(relative_directory_path):
    path_elements = relative_directory_path.split(os.sep)
    # Exclude files in a roles subdirectory.
    if 'roles' in path_elements:
        return True
    # Filter files in a tasks subdirectory.
    if 'tasks' in path_elements:
        return True
    for element in path_elements:
        # Do not include dot files or dirs
        if element.startswith('.'):
            return True
    # Exclude anything inside of group or host vars directories
    if 'group_vars' in path_elements or 'host_vars' in path_elements:
        return True
    return False


def could_be_playbook(project_path, dir_path, filename):
    if os.path.splitext(filename)[-1] not in ['.yml', '.yaml']:
        return None
    playbook_path = os.path.join(dir_path, filename)
    # Filter files that do not have either hosts or top-level
    # includes. Use regex to allow files with invalid YAML to
    # show up.
    matched = False
    try:
        with open(playbook_path, 'r', encoding='utf-8', newline='', errors='ignore') as f:
            for n, line in enumerate(f):
                if valid_playbook_re.match(line):
                    matched = True
                    break
                # Any YAML file can also be encrypted with vault;
                # allow these to be used as the main playbook.
                elif n == 0 and line.startswith('$ANSIBLE_VAULT;'):
                    matched = True
                    break
    except IOError:
        return None
    if not matched:
        return None
    return os.path.relpath(playbook_path, smart_str(project_path))


def _leaves_project(project_path, path):
    # True for a link that points outside of the project.
    if not os.path.islink(path):
        return False
    root = os.path.realpath(smart_str(project_path))
    target = os.path.realpath(path)
    return target != root and not target.startswith(root.rstrip(os.sep) + os.sep)


def _looks_like_yaml_inventory(inventory_path):
    # Cheap check on the first part of the file, without a YAML parser, so
    # that invalid YAML can still show up in the list.
    try:
        with open(inventory_path, 'r', encoding='utf-8', errors='ignore') as inv_file:
            text = inv_file.read(YAML_INVENTORY_READ_BYTES)
    except (OSError, ValueError):
        return False
    if '\0' in text:
        return False
    current_top = None
    child_indent = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#') or line.startswith(('---', '...', '%')):
            continue
        if line.startswith('-'):
            # A top level list, like a playbook.
            return False
        match = yaml_key_re.match(line)
        if not match:
            continue
        indent, key = len(match.group(1)), match.group(2)
        if indent == 0:
            if key in YAML_INVENTORY_TOP_KEYS:
                return True
            current_top = key
            child_indent = None
        elif current_top is not None:
            if child_indent is None:
                child_indent = indent
            if indent == child_indent and key in ('hosts', 'children'):
                return True
    return False


def could_be_inventory(project_path, dir_path, filename):
    # Decisions based exclusively on filename
    inventory_path = os.path.join(dir_path, filename)
    if _leaves_project(project_path, inventory_path):
        return None
    inventory_rel_path = os.path.relpath(inventory_path, smart_str(project_path))
    suspected_ext = os.path.splitext(filename)[-1]
    if suspected_ext in ['.yml', '.yaml'] and not filename.startswith('.') and _looks_like_yaml_inventory(inventory_path):
        return inventory_rel_path
    if filename in ['inventory', 'hosts']:
        # Users commonly name their inventory files these names
        return inventory_rel_path
    elif suspected_ext == '.ini' or os.access(inventory_path, os.X_OK):
        # Files with any of these extensions are always included
        return inventory_rel_path
    elif '.' in suspected_ext:
        # If not using those extensions, inventory must have _no_ extension
        return None

    # Filter files that do not use a character set consistent with
    # Ansible inventory mainly
    matched = False
    try:
        # only read through first 10 lines for performance
        with open(inventory_path, encoding='utf-8', errors='ignore') as inv_file:
            for i, line in enumerate(inv_file):
                if i > 10:
                    break
                elif valid_inventory_re.match(line):
                    matched = True
                    break
    except IOError:
        return None
    if not matched:
        return None
    return inventory_rel_path


def read_ansible_config(project_path, variables_of_interest):
    fnames = ['/etc/ansible/ansible.cfg']
    if project_path:
        fnames.append(os.path.join(project_path, 'ansible.cfg'))
    values = {}
    try:
        parser = ConfigParser()
        parser.read(fnames)
        if 'defaults' in parser:
            for var in variables_of_interest:
                if var in parser['defaults']:
                    values[var] = parser['defaults'][var]
    except Exception:
        logger.exception('Failed to read ansible configuration(s) {}'.format(fnames))
    return values
