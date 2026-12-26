# Copyright (c) 2017 Ansible by Red Hat
# All Rights Reserved.

# Python
import subprocess
import logging
import os

logger = logging.getLogger('awx.main.utils.reload')


def supervisor_service_command(command, service='*', communicate=True):
    """
    example use pattern of supervisorctl:
    # supervisorctl restart tower-processes:receiver tower-processes:factcacher
    """
    args = ['supervisorctl']

    supervisor_config_path = os.getenv('SUPERVISOR_CONFIG_PATH', None)
    if supervisor_config_path:
        args.extend(['-c', supervisor_config_path])

    args.extend([command, ':'.join(['tower-processes', service])])
    logger.debug('Issuing command to {} services, args={}'.format(command, args))
    supervisor_process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if communicate:
        restart_stdout, restart_err = supervisor_process.communicate()
        restart_code = supervisor_process.returncode
        if restart_code or restart_err:
            logger.error(
                'supervisorctl {} {} errored with exit code `{}`, stdout:\n{}stderr:\n{}'.format(
                    command, service, restart_code, restart_stdout.strip(), restart_err.strip()
                )
            )
        else:
            logger.debug('supervisorctl {} {} succeeded'.format(command, service))
    else:
        logger.info('Submitted supervisorctl {} command, not waiting for result'.format(command))


def stop_local_services(communicate=True):
    logger.warning('Stopping services on this node in response to user action')
    supervisor_service_command(command='stop', communicate=communicate)


def restart_container():
    """End the supervisor of this container. It is the main process, so the container ends and Kubernetes starts it again.

    Unlike stop_local_services, which leaves a container that runs and does nothing, this is visible (the restarts are counted) and it
    recovers without help when the reason is gone.
    """
    logger.warning('Shutting down the supervisor of this container, Kubernetes starts the container again')
    args = ['supervisorctl']
    supervisor_config_path = os.getenv('SUPERVISOR_CONFIG_PATH', None)
    if supervisor_config_path:
        args.extend(['-c', supervisor_config_path])
    # not waited for: this process is one of those that are stopped
    subprocess.Popen(args + ['shutdown'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
