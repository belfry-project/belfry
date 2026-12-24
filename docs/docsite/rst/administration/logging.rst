.. _ag_logging:

Logging and log aggregation
===========================

.. index::
   single: logging
   pair: logging; rsyslog

.. _ag_logfiles:

Where the logs are
------------------

Belfry does not write log files in the pods; all logs go to the standard output of the containers. Read them with ``kubectl logs``:

.. code-block:: bash

   kubectl logs -n <namespace> deploy/<name>-web -c <name>-web
   kubectl logs -n <namespace> deploy/<name>-task -c <name>-task
   kubectl logs -n <namespace> deploy/<name>-task -c <name>-ee

The ``web`` pod runs nginx, uWSGI (the API) and Daphne (the websockets) in the container ``<name>-web``. The ``task`` pod runs the dispatcher (which also runs the task manager and starts jobs), the websocket relay and the callback receiver (job output) in the container ``<name>-task``, and the Receptor in the container ``<name>-ee``. Both pods also have the containers ``redis`` and ``<name>-rsyslog``. Add ``--previous`` to read the logs of a container that restarted. See :ref:`ag_troubleshooting` for what to look for.

Logs of the operator that creates and updates these pods are in its own pod: ``kubectl logs -n <operator namespace> deploy/<operator deployment> -c awx-manager``. The name of the deployment depends on how the operator is installed.

Send logs to a log aggregator
-----------------------------

Belfry can send structured JSON logs to Splunk, Logstash (Elastic Stack), Loggly, Sumo Logic or any other HTTP, TCP or UDP receiver. Every pod has an rsyslog container that sends the logs; when the receiver is offline it keeps messages in a queue on disk.

Configure it with the settings of the ``logging`` category (``/api/v2/settings/logging/``):

``LOG_AGGREGATOR_ENABLED``
   Turns sending on. Default off.

``LOG_AGGREGATOR_HOST``, ``LOG_AGGREGATOR_PORT``
   Where to send to. For the protocol HTTPS the host can be a complete URL with a port; for TCP and UDP use host and port.

``LOG_AGGREGATOR_TYPE``
   One of ``logstash``, ``splunk``, ``loggly``, ``sumologic`` or ``other``.

``LOG_AGGREGATOR_PROTOCOL``
   ``https`` (default), ``tcp`` or ``udp``.

``LOG_AGGREGATOR_USERNAME``, ``LOG_AGGREGATOR_PASSWORD``
   Credentials of the receiver (for Splunk the HTTP Event Collector token is the password).

``LOG_AGGREGATOR_VERIFY_CERT``, ``LOG_AGGREGATOR_TCP_TIMEOUT``
   Verification of the HTTPS certificate (default on), and the connection timeout for HTTPS and TCP.

``LOG_AGGREGATOR_LEVEL``
   The minimum level for the ``awx`` logger: ``DEBUG``, ``INFO``, ``WARNING`` (default), ``ERROR`` or ``CRITICAL``.

``LOG_AGGREGATOR_LOGGERS``
   Which loggers send data. Default: ``awx``, ``activity_stream``, ``job_events``, ``system_tracking``, ``broadcast_websocket`` and ``job_lifecycle``.

``LOG_AGGREGATOR_INDIVIDUAL_FACTS``
   Send each fact of a system tracking scan as its own message.

``LOG_AGGREGATOR_ACTION_QUEUE_SIZE``, ``LOG_AGGREGATOR_ACTION_MAX_DISK_USAGE_GB``, ``LOG_AGGREGATOR_MAX_DISK_USAGE_PATH``
   The rsyslog queue: the number of messages in memory (131072 by default), how much disk (1 GB by default) the queue may use while the receiver is unreachable, and the directory for it (``/var/lib/awx``).

``LOG_AGGREGATOR_RSYSLOGD_DEBUG``
   High-verbosity debugging of rsyslog, to debug connection problems.

``API_400_ERROR_LOG_FORMAT``
   The format of the message that is logged when the API answers with a 4xx status. The default is ``status {status_code} received by user {user_name} attempting to access {url_path} from {remote_addr}``; ``{error}`` is also available.

For example, for Splunk:

.. code-block:: bash

   curl -u admin -X PATCH -H 'Content-Type: application/json' \
     -d '{"LOG_AGGREGATOR_HOST": "https://splunk.example.com:8088/services/collector/event",
          "LOG_AGGREGATOR_TYPE": "splunk",
          "LOG_AGGREGATOR_PASSWORD": "<HEC token>",
          "LOG_AGGREGATOR_ENABLED": true}' \
     https://belfry.example.com/api/v2/settings/logging/

Test the configuration with ``POST /api/v2/settings/logging/test/`` after you saved it: it sends a test message to the receiver with the current settings. A change of a ``LOG_AGGREGATOR`` setting reconfigures rsyslog in the pods without a restart.

The loggers
~~~~~~~~~~~

``awx``
   The service logs (what the containers write to the console), with the level of ``LOG_AGGREGATOR_LEVEL``.

``activity_stream``
   The changes made to objects, like the activity stream in the API (fields ``actor``, ``operation``, ``object1``, ``object2``, ``changes``).

``job_events``
   The job events as in the API (``/api/v2/jobs/<id>/job_events/``); the field ``host`` is called ``event_host`` and the fields of the event are in ``event_data``.

``system_tracking``
   The facts that jobs with *Enable Fact Cache* gather.

``broadcast_websocket``
   Errors about the broadcast of websocket metrics.

``job_lifecycle``
   Messages about how a job is processed (scheduled, started, finished).

Every message has the fields ``cluster_host_id``, ``level``, ``logger_name``, ``@timestamp`` and ``path``.

Elastic Stack
~~~~~~~~~~~~~

With Logstash as receiver, make Logstash parse the JSON in the ``message`` field:

.. code-block:: text

   filter {
     json {
       source => "message"
     }
   }

OpenTelemetry
~~~~~~~~~~~~~

Belfry has a log handler for OpenTelemetry, ``awx.main.utils.handlers.OTLPHandler`` (parameters ``endpoint``, ``protocol`` ``grpc`` or ``http``, and optional basic authentication). It is not one of the ``logging`` settings: the ``LOGGING`` setting defines an ``otel`` handler that does nothing by default, and you replace it in a settings file that you add with the operator's ``extra_settings_files`` (see :ref:`ag_configure_awx`). The file ``tools/docker-compose/ansible/roles/sources/templates/local_settings.py.j2`` in the Belfry repository shows how the development environment does it. This path is less tested than the log aggregator above.
