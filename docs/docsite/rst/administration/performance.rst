.. _ag_performance:

Performance
===========

.. index::
   pair: performance; tuning

This page lists the settings that matter when Belfry has to handle many jobs or a lot of job output. Measure first (see :ref:`ag_metrics`) and change one thing at a time.

Size the pods
-------------

Set resource requests and limits for the web, task and ``ee`` containers on the ``AWX`` resource; the parameters are in the `Operator reference <https://belfry-project.github.io/docs/operator/>`_. The limits of the task container decide the capacity of the control plane (see :ref:`ag_capacity`). The control plane spends its time on controlling jobs and on processing job output, and the output competes with the control of jobs for CPU. Scale the CPU with the memory (for example 1 CPU for 4 GB).

Run more task pods (and web pods) rather than very large ones when you need more throughput or availability. Vertical scaling of a task pod does not add web workers.

Job events and live output
--------------------------

``JOB_EVENT_WORKERS`` (a file setting, default 4)
   The number of callback receiver workers that write job events to the database. The operator raises it to the CPU limit of the task container when that is above 4. More than one worker per CPU, or fewer than 4, is not recommended.

``UI_LIVE_UPDATES_ENABLED`` (default on)
   Events are broadcast to all pods so the websocket can serve them to any client. With a large number of events and several pods this costs a lot; switch live updates off and the output of a job is only loaded when you reload its page.

``MAX_WEBSOCKET_EVENT_RATE`` (default 30)
   The maximum number of events per second sent to a client over the websocket.

``MAX_UI_JOB_EVENTS`` (default 4000)
   The number of events after which the UI truncates or hides events.

``EVENT_STDOUT_MAX_BYTES_DISPLAY`` (default 1024), ``MAX_EVENT_RES_DATA`` (default 700000)
   The size of the output of an event that is stored for display, and of the result data of an Ansible module; beyond this the value is truncated.

``LOCAL_STDOUT_EXPIRE_TIME`` (default 2592000 seconds, 30 days)
   How long the standard output of a job is kept as a file before it is removed (it can be created again when you download the output).

Scheduling many jobs
--------------------

New jobs start as ``pending``. The *task manager* runs periodically, decides on which instance group and instance each job runs, and starts it.

``START_TASK_LIMIT`` (default 100)
   The maximum number of jobs one run of the task manager starts. If jobs remain, another run follows immediately. Raise it only if there are many pending jobs and capacity is free, and watch ``task_manager__schedule_seconds``.

``TASK_MANAGER_TIMEOUT`` (default 300 seconds) and ``TASK_MANAGER_TIMEOUT_GRACE_PERIOD`` (default 60 seconds)
   After the timeout a run of the task manager stops looking for more work and saves what it has done. It is killed after the timeout and the grace period.

Do not create thousands of job slices or workflow nodes at once: the scheduler is not made for that. Job slicing is meant to scale a job over the capacity that you have.

Database
--------

Database connections come from the callback receiver workers, the dispatcher workers (roughly the capacity of the instance plus a few), the uWSGI workers and some background services, on every pod. Keep ``max_connections`` of PostgreSQL well above the total; the metric ``awx_database_connections_total`` shows the actual number. A job releases its database connection once it has started, so running jobs do not use a connection each.

Tune PostgreSQL for your memory; the usual starting points are ``shared_buffers`` of 15-25% of the RAM, ``work_mem`` of (RAM * 0.25 / ``max_connections``) and ``maintenance_work_mem`` of about 5% of the RAM. Keep autovacuum on. With the operator-managed database these are set through ``postgres_extra_settings`` of the ``AWX`` resource; for an external database use its own tools.

Heavy API use
-------------

For clients that make many requests: use a load balancer, limit the request rate, avoid polling a job for its status (use notifications), and use inventory sources instead of creating hosts one by one through the API. See :doc:`../rest_api/pagination` for the page size.
