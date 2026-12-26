"""A node that finds a higher version at a peer stops its services; it must then not stay Ready, and a gone peer does not count."""

from unittest import mock

import pytest

from awx.main.management.commands.check_instance_ready import Command
from awx.main.models import Instance
from awx.main.tasks import system
from awx.main.tasks.system import _heartbeat_check_versions
from awx.main.utils import reload

THIS = 'task-new'
PEER = 'task-old'


@pytest.fixture
def nodes():
    this = Instance.objects.create(
        hostname=THIS, uuid='00000000-0000-0000-0000-0000000000a1', node_type='control', version='1.4.1', capacity=50, node_state='ready'
    )
    peer = Instance.objects.create(
        hostname=PEER, uuid='00000000-0000-0000-0000-0000000000a2', node_type='control', version='1.4.2', capacity=50, node_state='ready'
    )
    return this, peer


@pytest.fixture
def stop():
    # the code of this node is at version 1.4.1; the services themselves cannot be stopped in a test
    with mock.patch.object(system, 'awx_application_version', '1.4.1'), mock.patch.object(system, 'stop_local_services') as stop_local_services:
        yield stop_local_services


def check(this):
    _heartbeat_check_versions(this, list(Instance.objects.all()))


@pytest.mark.django_db
def test_higher_version_of_a_running_peer_stops_this_node_and_it_is_not_ready(nodes, stop, settings):
    settings.DEBUG = False
    this, peer = nodes
    with pytest.raises(RuntimeError):
        check(this)
    stop.assert_called_once()
    this.refresh_from_db()
    assert this.node_state == Instance.States.UNAVAILABLE
    assert this.capacity == 0
    assert PEER in this.errors and '1.4.2' in this.errors
    with mock.patch.object(Instance.objects, 'me', return_value=this), pytest.raises(Exception) as readiness:
        Command().handle()  # what the readiness probe of the pod runs
    assert 'not ready' in str(readiness.value)


@pytest.mark.django_db
def test_record_of_a_peer_that_shut_down_is_ignored(nodes, stop, settings):
    settings.DEBUG = False
    this, peer = nodes
    peer.mark_offline(errors='Instance received normal shutdown signal')
    check(this)
    stop.assert_not_called()
    this.refresh_from_db()
    assert this.node_state == Instance.States.READY


@pytest.mark.django_db
def test_lower_or_equal_version_of_a_peer_is_fine(nodes, stop, settings):
    settings.DEBUG = False
    this, peer = nodes
    Instance.objects.filter(pk=peer.pk).update(version='1.4.1')
    check(this)
    Instance.objects.filter(pk=peer.pk).update(version='1.3.0')
    check(this)
    stop.assert_not_called()


@pytest.mark.django_db
def test_old_node_stops_during_a_rolling_upgrade_but_the_new_node_goes_on(nodes, stop, settings):
    settings.DEBUG = False
    old, new = nodes[0], nodes[1]  # 1.4.1 and 1.4.2, both running
    with pytest.raises(RuntimeError):
        check(old)
    stop.assert_called_once()
    stop.reset_mock()
    with mock.patch.object(system, 'awx_application_version', '1.4.2'):
        check(new)  # the higher version sees the lower one: nothing happens
    stop.assert_not_called()
    new.refresh_from_db()
    assert new.node_state == Instance.States.READY


@pytest.mark.django_db
def test_on_kubernetes_the_container_starts_again_instead_of_staying_idle(nodes, stop, settings):
    settings.DEBUG, settings.IS_K8S = False, True
    this, peer = nodes
    with mock.patch.object(system, 'restart_container') as restart_container, pytest.raises(RuntimeError):
        check(this)
    restart_container.assert_called_once()
    stop.assert_not_called()  # stopped services in a container that runs would look healthy and do nothing


@pytest.mark.django_db  # the filter of the log reads a setting
def test_restart_container_ends_the_supervisor_with_its_own_configuration(monkeypatch):
    monkeypatch.setenv('SUPERVISOR_CONFIG_PATH', '/etc/supervisord_task.conf')
    with mock.patch.object(reload.subprocess, 'Popen') as popen:
        reload.restart_container()
    assert popen.call_args.args[0] == ['supervisorctl', '-c', '/etc/supervisord_task.conf', 'shutdown']
