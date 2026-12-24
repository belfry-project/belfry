.. _ag_troubleshooting:

Troubleshooting on Kubernetes
=============================

.. index::
   single: troubleshooting

In the commands below, ``<name>`` is the name of your ``AWX`` resource and ``<ns>`` its namespace. A Belfry installation consists of the deployments ``<name>-web`` and ``<name>-task``, a StatefulSet for the managed PostgreSQL database (unless you use an external one) and, during an installation or an upgrade, a *migration job*. The operator creates and updates all of them.

Where the logs are
------------------

All logs are written to the console of the containers; there are no log files to look for in the pods.

.. code-block:: bash

   kubectl -n <ns> get pods
   kubectl -n <ns> logs deploy/<name>-web -c <name>-web         # API, UI, websockets
   kubectl -n <ns> logs deploy/<name>-task -c <name>-task       # dispatcher, task manager, job output
   kubectl -n <ns> logs deploy/<name>-task -c <name>-ee         # Receptor
   kubectl -n <ns> logs <pod> -c <init container name>          # init containers, e.g. init-database
   kubectl -n <ns> logs job/<migration job name>                 # migrations
   kubectl -n <ns> describe pod <pod>                            # events: scheduling, image pulls, probes
   kubectl -n <ns> get awx <name> -o yaml                        # status and conditions of the resource

The logs of the operator (the container ``awx-manager`` in the operator pod) show what it does when it applies the ``AWX`` resource and why that failed. The jobs themselves show their output in Belfry; a job in a container group also has a pod in the namespace of the group while it runs. See :ref:`ag_logging` for sending logs to a log system. The public endpoint ``/api/v2/ping/`` shows the version, the instances with their last heartbeat and capacity, and the instance groups, without logging in.

Pods do not start
-----------------

Look at the state in ``kubectl get pods`` and the events in ``kubectl describe pod``:

``Pending``
   The pod is not scheduled: the cluster has too few CPU or memory for the requests, no node matches a ``node_selector`` or toleration you set, or a PersistentVolumeClaim (the database or the projects volume) cannot be bound. The events tell which.

``ImagePullBackOff`` or ``ErrImagePull``
   The image cannot be pulled: wrong name or tag, a registry that needs an image pull secret, or no network access to ``ghcr.io``. Images are ``ghcr.io/belfry-project/belfry`` and ``belfry-ee``; a mirror needs the image parameters of the ``AWX`` resource.

``Init:0/N`` or another ``Init`` state that does not end
   An init container is waiting. In the task pod the container ``init-database`` runs ``wait-for-migrations``: it waits until the database is reachable and all migrations are applied (see the next section). Read its log; it prints ``Waiting for database migrations...`` and the attempts.

``CrashLoopBackOff`` or ``Error``
   Read the log of the container with ``--previous``. Frequent causes: the database is not reachable or the password in ``<name>-postgres-configuration`` is wrong; the ``SECRET_KEY`` secret is missing; the container is killed for exceeding its memory limit (``OOMKilled`` in ``describe``); the ``redis`` container needs capabilities that the cluster does not allow (see the parameters for the Redis container in the Operator reference).

``Running`` but not ``Ready``
   The readiness probe fails. The web pod answers ``/api/v2/ping/`` on port 8052. The task pod runs ``awx-manage check_instance_ready``, which fails while the instance is not in the state *ready* (see "No task instances are READY" below).

If the operator itself is the problem (the ``AWX`` resource has no pods, or its status shows a failure), read the operator log.

A migration hangs or fails
--------------------------

When the image changes, the operator runs the database migrations in a Job named ``<name>-migration-<hash>`` (``kubectl -n <ns> get jobs``) that runs ``awx-manage migrate --noinput``. The task pods wait for it (the init container ``init-database``), and the operator waits for it for about 15 minutes (180 checks, 5 seconds apart) and then stops with the message ``Migration Job ... was not confirmed successful``.

1. Read the log of the job pod: ``kubectl -n <ns> logs job/<migration job name>``. A migration that is busy prints nothing for a long time on a large database (for example one with many job events); give it time before you decide that it hangs, and do not delete the pod while it works.
2. If it cannot connect, fix the database first (pod state, service, secret), see the log above.
3. If it waits on the database, another connection may hold locks. Look at the active queries in PostgreSQL (``pg_stat_activity``); old web and task pods that are still running during the upgrade are the usual suspects.
4. A job that has failed for good is deleted and created again by the operator on the next reconcile. You can force this by deleting the failed Job.
5. To see what is left to do, run in a pod: ``awx-manage showmigrations | grep '\[ \]'`` (every line is a migration that is not applied).

Before you retry an upgrade that has failed halfway, make sure you have a backup (see the `backup and restore guide <https://belfry-project.github.io/docs/backup-restore/>`_).

Jobs stay pending
-----------------

A job is ``pending`` until the task manager has found an instance group with capacity and a control instance. Open the job in the API (``/api/v2/jobs/<id>/``): ``job_explanation`` says *This job is not ready to start because there is not enough available capacity* when capacity is the problem. Check, in this order:

1. **Is there a control instance?** ``/api/v2/ping/`` lists the instances. If no task pod is ``ready`` and enabled, nothing is scheduled; see the next section.
2. **Is the group full?** ``/api/v2/instance_groups/`` shows ``capacity``, ``consumed_capacity`` and ``percent_capacity_remaining``. A container group that has ``max_forks`` or ``max_concurrent_jobs`` set stops starting jobs when the limit is reached, and the capacity of the task pods is limited by the resource limits you set (see :ref:`ag_capacity` and :ref:`ag_ext_exe_env`). Raise a limit, or wait.
3. **Does the job's instance group exist and have instances?** The groups of the job template, inventory and organization are tried; if one of them is empty and ``default`` is not in the list, the job never starts. Check the groups on those three objects and ``prevent_instance_group_fallback``.
4. **Is the Kubernetes API refusing pods?** For a container group, a pod that is forbidden or over the resource quota of the namespace keeps the job pending (quota) or makes it fail with an error in *Error Details* (permissions). Look at the events of the namespace and the log of the task container.
5. **Does it wait for a dependency?** A job waits for the update of its project or inventory source, if the update runs on launch.
6. **Is the task manager slow?** With thousands of pending jobs see :ref:`ag_performance`; the metric ``task_manager__schedule_seconds`` shows how long a run takes.

"No task instances are READY and Enabled"
-----------------------------------------

The web pod gives this error (``No task instances are READY and Enabled.`` in the log of the web container, and a job or other task that is not started) when it has to hand work to a control instance and there is none that is ``ready`` and enabled with a capacity above 0. Each task pod registers itself as an instance when it starts and updates its heartbeat. Check:

- ``kubectl get pods``: is a task pod running and ready? If it waits in ``init-database``, see the sections on pods and on migrations: the task pod does not register before the migrations are applied.
- ``/api/v2/ping/`` or ``/api/v2/instances/``: is there an instance of type ``control`` with a recent heartbeat? The ``node_state`` and ``errors`` fields say why an instance is not ready, for example that its health check reported 0 CPU or memory, or that other pods found it unresponsive.
- Is the instance ``enabled``? An administrator can disable it in the API (``/api/v2/instances/<id>/``); enable it again.
- Is its ``capacity`` above 0? A capacity adjustment of 0, or a memory limit that is too low for one fork, give no capacity (see :ref:`ag_capacity`).
- Read the log of the task container for errors about the database or the dispatcher.

``awx-manage list_instances`` in a task pod shows the instances and their capacity. A stale instance of a pod that no longer exists is removed automatically after a while (see :ref:`ag_ext_exe_env`).

Login problems
--------------

The login page loads but logging in does not work or loops back to the login page
   Belfry sets its session and CSRF cookies as secure cookies, so a browser does not send them over plain HTTP. Log in over HTTPS (through the ingress or route with TLS). If you must use HTTP for a test, set ``session_cookie_secure: 'False'`` and ``csrf_cookie_secure: 'False'`` on the ``AWX`` resource (see the Operator reference); do not do that in production.

"CSRF verification failed" or "Origin checking failed"
   The address in the browser does not match what Belfry sees, for example TLS ends at a proxy or load balancer. Add the public URL to ``CSRF_TRUSTED_ORIGINS`` (see :ref:`ag_proxies`).

"Invalid username/password"
   Check the password of the initial administrator in the secret ``<name>-admin-password`` (``kubectl get secret <name>-admin-password -o jsonpath='{.data.password}' | base64 -d``). The operator sets it when the administrator is created; changing the secret later does not change the password of an existing user. Reset it with ``awx-manage update_password --username=<user> --password=<new>`` in a pod.

A user from LDAP, SAML or another external login cannot log in
   Belfry supports local users only at the moment. Users that were created by an external login stay as records but have no usable password: an administrator has to set a password (``awx-manage update_password``, or in the API) before they can log in.

"You have to log in again" all the time
   The idle time ``SESSION_COOKIE_AGE`` is short (30 minutes by default), the user hit a session limit (``SESSIONS_PER_USER``), or the browser keeps an old cookie (see :ref:`ag_session_limits`).

The API answers 401 for a script
   The script has to use basic authentication, and ``AUTH_BASIC_ENABLED`` must be on. Belfry has no API tokens.

The live output of a job does not update
----------------------------------------

The browser streams events over a websocket (``/websocket/``). Your ingress, route or proxy must pass websocket connections (the ``Upgrade`` header) to the web service, and the idle timeout must be long enough. With ``UI_LIVE_UPDATES_ENABLED`` off, the output only loads when you reload the page (see :ref:`ag_performance`).

Get more information
--------------------

``no_log`` on the ``AWX`` resource decides whether the operator hides the output of its failed tasks; set it to ``false`` to see them in the operator log. In the pods, ``awx-manage`` has many diagnostic commands (see :doc:`../rest_api/awx-manage`), and ``/api/v2/settings/logging/`` can send the debug logs to a log system for analysis. If you report a problem in a `Belfry issue <https://github.com/belfry-project/belfry/issues>`_, include the Belfry version (from ``/api/v2/ping/``), the operator version, your Kubernetes distribution and the relevant log lines.
