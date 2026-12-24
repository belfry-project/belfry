.. _ir_notifications_reference:

Supported attributes for custom notifications
=============================================

.. index::
   pair: notification; attributes
   pair: notification messages; custom

This section lists the job attributes and variables you can use in custom messages of notifiers, and how to write them. See :ref:`ug_custom_notifications` for how to customize messages.

Use double curly braces to insert a value. Use dots to reach an attribute, for example ``{{ job.summary_fields.inventory.name }}``. You can add any plain text around the braces. A custom message can use several variables:

.. code-block:: none

   {{ job_friendly_name }} {{ job.id }} ran on {{ job.execution_node }} in {{ job.elapsed }} seconds.

Belfry only gives a message the attributes listed here. An attribute is available only if the job has it. For example, a project update has no ``playbook``.

Job attributes
--------------

These attributes belong to the ``job`` variable:

- ``allow_simultaneous`` - (boolean) whether the job template of this job allows concurrent jobs
- ``artifacts`` - (dictionary) the artifacts set by the job
- ``controller_node`` - (string) the instance that controls the job
- ``created`` - (datetime) when the job was created
- ``custom_virtualenv`` - (string) the custom virtual environment of the job, if any
- ``description`` - (string) the description of the job
- ``diff_mode`` - (boolean) whether changes to templated files are shown in the output
- ``elapsed`` - (decimal) the time in seconds that the job ran
- ``execution_node`` - (string) the node the job ran on
- ``failed`` - (boolean) true if the job failed
- ``finished`` - (datetime) when the job finished
- ``force_handlers`` - (boolean) whether handlers run even if a task fails on that host
- ``forks`` - (integer) the number of forks requested for the job
- ``id`` - (integer) the ID of the job
- ``job_explanation`` - (string) why the job could not run, if it could not
- ``job_slice_count`` - (integer) the number of slices if the job is part of a sliced job (1 if it is not sliced)
- ``job_slice_number`` - (integer) the number of the slice this job runs
- ``job_tags`` - (string) only tasks with these tags run
- ``job_type`` - (choice) ``run`` or ``check``
- ``launch_type`` - (choice) ``manual``, ``relaunch``, ``callback``, ``scheduled``, ``dependency``, ``workflow``, ``webhook``, ``sync`` or ``scm``
- ``limit`` - (string) the host limit of the job, if any
- ``modified`` - (datetime) when the job was last modified
- ``name`` - (string) the name of the job
- ``playbook`` - (string) the playbook that ran
- ``scm_branch`` - (string) the branch, tag or commit of the project used for the job
- ``scm_revision`` - (string) the revision of the project used for the job, if available
- ``skip_tags`` - (string) tasks with these tags are skipped
- ``start_at_task`` - (string) the job starts at the task with this name
- ``started`` - (datetime) when the job started
- ``status`` - (choice) ``new``, ``pending``, ``waiting``, ``running``, ``successful``, ``failed``, ``error`` or ``canceled``
- ``timeout`` - (integer) the time in seconds after which the job is canceled
- ``type`` - (string) the kind of job
- ``url`` - (string) the API URL of the job
- ``use_fact_cache`` - (boolean) whether the job stores facts
- ``verbosity`` - (choice) 0 to 5, from Normal to WinRM Debug

Host counts
-----------

``job.host_status_counts`` holds the number of hosts for each result:

- ``skipped`` (integer)
- ``ok`` (integer)
- ``changed`` (integer)
- ``failures`` (integer)
- ``dark`` (integer)
- ``processed`` (integer)
- ``rescued`` (integer)
- ``ignored`` (integer)
- ``failed`` (boolean)

Summary fields
--------------

``job.summary_fields`` holds data about related resources:

- ``inventory``

  - ``id`` - (integer) the ID of the inventory
  - ``name`` - (string) the name of the inventory
  - ``description`` - (string) the description of the inventory
  - ``has_active_failures`` - (boolean) (deprecated) whether any host in the inventory has failed
  - ``total_hosts`` - (integer) (deprecated) the number of hosts in the inventory
  - ``hosts_with_active_failures`` - (integer) (deprecated) the number of hosts with active failures
  - ``total_groups`` - (integer) (deprecated) the number of groups in the inventory
  - ``has_inventory_sources`` - (boolean) (deprecated) whether the inventory has inventory sources
  - ``total_inventory_sources`` - (integer) the number of inventory sources of the inventory
  - ``inventory_sources_with_failures`` - (integer) the number of inventory sources with failures
  - ``organization_id`` - (integer) the ID of the organization of the inventory
  - ``kind`` - (choice) empty for a regular inventory, ``smart`` or ``constructed``

- ``project``

  - ``id`` - (integer) the ID of the project
  - ``name`` - (string) the name of the project
  - ``description`` - (string) the description of the project
  - ``status`` - (choice) ``new``, ``pending``, ``waiting``, ``running``, ``successful``, ``failed``, ``error``, ``canceled``, ``never updated``, ``ok`` or ``missing``
  - ``scm_type`` - (choice) empty (manual), ``git``, ``svn`` or ``archive``

- ``job_template``

  - ``id`` - (integer) the ID of the job template
  - ``name`` - (string) the name of the job template
  - ``description`` - (string) the description of the job template

- ``unified_job_template``

  - ``id`` - (integer) the ID of the template that created the job
  - ``name`` - (string) the name of that template
  - ``description`` - (string) the description of that template
  - ``unified_job_type`` - (choice) the kind of job, such as ``job``, ``workflow_job`` or ``project_update``

- ``instance_group``

  - ``id`` - (integer) the ID of the instance group
  - ``name`` - (string) the name of the instance group

- ``created_by``

  - ``id`` - (integer) the ID of the user who started the job
  - ``username`` - (string) the user name
  - ``first_name`` - (string) the first name
  - ``last_name`` - (string) the last name

- ``schedule``

  - ``id`` - (integer) the ID of the schedule that started the job
  - ``name`` - (string) the name of the schedule
  - ``description`` - (string) the description of the schedule
  - ``next_run`` - (datetime) when the schedule runs next

- ``labels``

  - ``count`` - (integer) the number of labels
  - ``results`` - a list of dictionaries, one for each label, for example ``{"id": 5, "name": "database jobs"}``

Other variables
---------------

You can also use these variables in a message:

- ``approval_node_name`` - (string) the name of the approval node
- ``approval_status`` - (choice) ``approved``, ``denied`` or ``timed_out``
- ``url`` - (string) the URL in the Belfry UI of the job that caused the notification. This applies to start, success, error and approval notifications.
- ``workflow_url`` - (string) the URL of the approval node, so that the recipient can open the workflow job to see what is waiting (for example ``This node can be viewed at: {{ workflow_url }}``). For approval notifications, ``url`` and ``workflow_url`` are the same.
- ``job_friendly_name`` - (string) the kind of job, for example ``Job``, ``Project Update``, ``Inventory Update``, ``Workflow Job``, ``System Job`` or ``AdHoc Command``
- ``job_metadata`` - (string) metadata of the job as a JSON string. For example:

  .. code-block:: none

     {'url': 'https://belfry.example.com/jobs/playbook/13',
      'traceback': '',
      'status': 'running',
      'started': '2026-08-07T21:46:38.362630+00:00',
      'project': 'Stub project',
      'playbook': 'ping.yml',
      'name': 'Stub Job Template',
      'limit': '',
      'inventory': 'Stub Inventory',
      'id': 42,
      'hosts': {},
      'friendly_name': 'Job',
      'finished': False,
      'credential': 'Stub credential',
      'created_by': 'admin'}
