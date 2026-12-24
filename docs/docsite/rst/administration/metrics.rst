.. _ag_metrics:

Metrics
=======

.. index::
   pair: metrics; prometheus

Belfry exposes Prometheus metrics at ``/api/v2/metrics/``. They contain counts (users, organizations, projects, job templates, schedules, active sessions), the jobs that are pending and running, the capacity of every instance, the number of database connections and metrics of the subsystems (task manager, callback receiver, dispatcher, websockets).

The endpoint answers in the Prometheus text format, or as JSON when the request asks for ``application/json``. Two query parameters limit the output: ``?subsystemonly=1`` returns only the subsystem metrics and ``?dbonly=1`` only the metrics that come from the database.

Who can read the metrics
------------------------

Only a system administrator or a system auditor can read the endpoint. Belfry has no API tokens, so Prometheus authenticates with basic authentication of such a user (a system auditor is enough, and safer), as long as ``AUTH_BASIC_ENABLED`` is on. Alternatively the setting ``ALLOW_METRICS_FOR_ANONYMOUS_USERS`` (category ``authentication``, default off) lets anyone who can reach the endpoint read it. Only turn that on if the service is not reachable from outside the cluster, for example with a ``NetworkPolicy``.

Scrape the metrics with Prometheus
----------------------------------

Add a scrape configuration. Use the address of the web service that Prometheus can reach, and keep the password in a Kubernetes secret that is mounted into Prometheus:

.. code-block:: yaml

   scrape_configs:
     - job_name: belfry
       metrics_path: /api/v2/metrics/
       scheme: https
       scrape_interval: 15s
       basic_auth:
         username: metrics-reader
         password_file: /etc/prometheus/secrets/belfry-password
       static_configs:
         - targets:
             - belfry.example.com

Use ``tls_config`` to give Prometheus the CA of your certificate, and avoid ``insecure_skip_verify``. A query such as ``awx_sessions_total{type="user"}`` then shows the number of active user sessions.

Useful metrics
--------------

``awx_instance_capacity``, ``awx_instance_consumed_capacity``, ``awx_instance_remaining_capacity``
   The capacity of every instance (see :ref:`ag_capacity`).

``awx_pending_jobs_total``, ``awx_running_jobs_total``
   Jobs that wait and jobs that run. A pending number that stays high while capacity is free points to a problem with scheduling (see :ref:`ag_troubleshooting`).

``awx_database_connections_total``
   The open database connections; compare with ``max_connections`` of PostgreSQL.

``callback_receiver_event_processing_avg_seconds``
   How far the callback receiver lags behind in processing job output. If it stays high, there are too few control resources for the job output: raise the CPU limit of the task pod (and with it ``JOB_EVENT_WORKERS``), run more task pods, or lower the capacity adjustment of the instances.

``task_manager__schedule_seconds``
   How long a run of the task manager takes (see :ref:`ag_performance`).

``awx_instance_status_total``, ``awx_status_total``
   Job counts per status per instance and in total.
