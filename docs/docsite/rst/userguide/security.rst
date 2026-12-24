.. _ug_security:

Security
========

.. index::
   single: security

This page explains how Belfry keeps jobs apart and how you control which files a job can see. For who may do what in Belfry, see :ref:`rbac-ug`.

Belfry runs every job in an execution environment, which is a container image. See :ref:`ug_execution_environments`. By default the only data from the host that a job can see is its own project.

For credential security, users can upload SSH keys that are protected by a passphrase and set the unlock password to "ask", so that Belfry prompts for it when the job starts. Passwords can also be prompted for at launch instead of being stored in the database.

.. _ug_isolation:

Isolation settings
------------------

.. index::
   pair: isolation; settings
   pair: playbooks; process isolation

Two settings in **Settings**, **Job** control the isolation:

- **Job execution path** (``AWX_ISOLATION_BASE_PATH``): the directory where Belfry creates temporary directories for job execution and isolation, for example for credential files. The default is the system temporary directory.
- **Paths to expose to isolated jobs** (``AWX_ISOLATION_SHOW_PATHS``): paths on the execution node that are hidden by default and that you want to mount into the job container. Enter one path per line, in the format ``HOST-DIR[:CONTAINER-DIR[:OPTIONS]]``. The default is empty.

You can also read and change both settings through the REST API at ``/api/v2/settings/jobs/``.
