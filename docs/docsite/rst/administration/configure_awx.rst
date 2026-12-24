.. _ag_configure_awx:

Settings
========

.. index::
   single: settings
   single: extra_settings

Belfry has two kinds of settings.

**Database settings** are stored in the database, apply to all pods and can be changed at run time through the API. They are grouped in categories (``authentication``, ``jobs``, ``logging``, ``system``, ``ui`` and a few more). The values are validated and take effect without restarting the pods.

**File settings** are Python settings loaded when a pod starts, from ``/etc/tower/settings.py`` and ``/etc/tower/conf.d/*.py`` (or the directory named by the ``AWX_SETTINGS_DIR`` environment variable). On Kubernetes the operator writes these files from the ``AWX`` custom resource. A setting that is defined in a file is read-only in the API.

Change settings through the API
-------------------------------

Only a system administrator (or a system auditor, read-only) can see and change the categories.

.. code-block:: bash

   # list the categories
   curl -u admin https://belfry.example.com/api/v2/settings/

   # show the settings of a category
   curl -u admin https://belfry.example.com/api/v2/settings/jobs/

   # change a setting
   curl -u admin -X PATCH -H 'Content-Type: application/json' \
     -d '{"DEFAULT_JOB_TIMEOUT": 3600}' \
     https://belfry.example.com/api/v2/settings/jobs/

A ``DELETE`` on ``/api/v2/settings/<category>/`` resets all settings of that category to their defaults; read-only (file) settings are not affected. Secret values (for example ``LOG_AGGREGATOR_PASSWORD``) are shown as ``$encrypted$``; sending that string back keeps the stored value.

The documentation of every setting (label, help text, default, current value) is in the response of an ``OPTIONS`` request on the same URL. The settings that matter most for operating Belfry are described in the pages of this guide.

Change file settings with the operator
--------------------------------------

Set ``extra_settings`` on the ``AWX`` resource to add settings to ``/etc/tower/settings.py``, or ``extra_settings_files`` to mount your own settings files (from ConfigMaps or Secrets) into ``/etc/tower/conf.d/``:

.. code-block:: yaml

   spec:
     extra_settings:
       - setting: MAX_PAGE_SIZE
         value: "500"
       - setting: LOG_AGGREGATOR_LEVEL
         value: "'DEBUG'"

The ``value`` is a Python expression, so a string needs its own quotes (``"'DEBUG'"``). Settings added this way are read-only in the API; to change them, change the ``AWX`` resource, and the operator restarts the pods. The parameters are described in the `Operator reference <https://belfry-project.github.io/docs/operator/>`_.

Some settings are only available as file settings, for example ``MAX_PAGE_SIZE`` (see :doc:`../rest_api/pagination`), ``JOB_EVENT_WORKERS`` and ``CSRF_TRUSTED_ORIGINS``.

.. note::

   The environment variables ``SYSTEM_TASK_ABS_CPU``, ``SYSTEM_TASK_ABS_MEM``, ``SYSTEM_TASK_FORKS_CPU`` and ``SYSTEM_TASK_FORKS_MEM`` are also read as settings. The operator sets the first two from the resource limits of the task pod; see :ref:`ag_capacity`.
