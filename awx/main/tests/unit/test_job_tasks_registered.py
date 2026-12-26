"""Every task and every Run* class of awx/main/tasks/jobs.py must be registered with the dispatcher (a helper put between a decorator and its class breaks that)."""

import pytest
from dispatcherd.publish import default_registry
from dispatcherd.utils import serialize_task

from awx.main.tasks import jobs

NAMES = ['dispatch_waiting_jobs', 'RunJob', 'RunProjectUpdate', 'RunInventoryUpdate', 'RunAdHocCommand', 'RunSystemJob']


@pytest.mark.parametrize('name', NAMES)
def test_registered(name):
    assert serialize_task(getattr(jobs, name)) in default_registry.lookup_dict, name


def test_every_run_class_is_in_the_list():
    found = {n for n, v in vars(jobs).items() if n.startswith('Run') and isinstance(v, type) and v.__module__ == jobs.__name__}
    assert found <= set(NAMES), found - set(NAMES)
