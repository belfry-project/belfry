.. _ag_manage_utility:

The *awx-manage* Utility
-------------------------------

.. index:: 
   single: awx-manage

The ``awx-manage`` utility is used to access detailed internal information of Belfry. In a Kubernetes deployment, run it in the task container of a ``-task`` pod, for example ``kubectl exec -it deploy/<name>-task -c <name>-task -- awx-manage <command>``. Commands for ``awx-manage`` should run as the ``awx`` user only.

.. warning:: 
         Running awx-manage commands via playbook is not recommended or supported.

Inventory Import
~~~~~~~~~~~~~~~~

.. index:: 
   single: awx-manage; inventory import

``awx-manage`` is a mechanism by which an AWX administrator can import inventory directly into AWX, for those who cannot use inventory sources.

To use ``awx-manage`` properly, you must first create an inventory in AWX to use as the destination for the import.

For help with ``awx-manage``, run the following command: ``awx-manage inventory_import [--help]``

The ``inventory_import`` command synchronizes an AWX inventory object with a text-based inventory file, dynamic inventory script, or a directory of one or more of the above as supported by core Ansible.

When running this command, specify either an ``--inventory-id`` or ``--inventory-name``, and the path to the Ansible inventory source (``--source``).

::

    awx-manage inventory_import --source=/ansible/inventory/ --inventory-id=1 

By default, inventory data already stored in AWX blends with data from the external source. To use only the external data, specify ``--overwrite``. To specify that any existing hosts get variable data exclusively from the ``--source``, specify ``--overwrite-vars``. The default behavior adds any new variables from the external source, overwriting keys that already exist, but preserves any variables that were not sourced from the external data source.

::

    awx-manage inventory_import --source=/ansible/inventory/ --inventory-id=1 --overwrite


.. note::

    Edits and additions to Inventory host variables persist beyond an inventory sync as long as ``--overwrite-vars`` is **not** set. 


Cleanup of old data
~~~~~~~~~~~~~~~~~~~

.. index:: 
   single: awx-manage, data cleanup

``awx-manage`` has a variety of commands used to clean old data from AWX. The AWX administrators can use the Management Jobs interface for access or use the command line. 

-  ``awx-manage cleanup_jobs [--help]``

This permanently deletes the job details and job output for jobs older than a specified number of days.

-  ``awx-manage cleanup_activitystream [--help]``


Cluster management
~~~~~~~~~~~~~~~~~~~~

.. index:: 
   single: awx-manage; cluster management

.. note::
    Some ``awx-manage`` commands change the state of a whole cluster. If you are not sure what a command does, ask in a `Belfry issue <https://github.com/belfry-project/belfry/issues>`_ before running it.

``awx-manage list_instances``
   Lists the instance groups with their capacity and the instances in each group (hostname, capacity, node type, version and last heartbeat). Instances with capacity 0 and disabled instances are marked (in colour, unless you pass ``--no-color``). Use it to see whether a control instance is ready; see :ref:`ag_troubleshooting`.

``awx-manage deprovision_instance --hostname=<name>``
   Removes an instance from the database. On Kubernetes the operator removes instances of task pods that have gone away by itself; use this for an instance that is left over.

``awx-manage unregister_queue --queuename=<name>``
   Removes an instance group that is no longer used.

``awx-manage update_password --username=<name> --password=<new password>``
   Sets the password of a local user, for example to recover the administrator (see :ref:`ag_secret_handling`).

``awx-manage regenerate_secret_key``
   Re-encrypts all secrets in the database with a new key. Read :ref:`ag_secret_handling` and make a backup first.

For the settings that these pages describe see :doc:`../administration/index`.


Indirect node counting
~~~~~~~~~~~~~~~~~~~~~~

An administrator can temporarily disable indirect node counting when diagnosing
performance issues. Indirect node counting is enabled by default.

::

    awx-manage set_indirect_node_counting --disable

To resume processing indirect managed nodes, run:

::

    awx-manage set_indirect_node_counting --enable

The command updates the controller setting and clears the setting cache across
the cluster. Allow the change to propagate to workers before launching a job
that must use the new value. A service restart is not required.


.. _ag_token_utility:

Session management
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index:: 
   single: awx-manage; session management

``expire_sessions``
^^^^^^^^^^^^^^^^^^^^^^^^

Use this command to terminate all sessions or all sessions for a specific user. Consider using this command when a user changes role in an organization, is removed from a team or organization, or the administrator wants to ensure the user can no longer execute jobs due to membership in these groups.

::

	$ awx-manage expire_sessions


This command terminates all sessions by default. The users associated with those sessions will be consequently logged out. To only expire the sessions of a specific user, you can pass their username using the ``--user`` flag (specify actual username for ``example_user`` below):

::

	$ awx-manage expire_sessions --user example_user



``clearsessions``
^^^^^^^^^^^^^^^^^^^^^^^^

Use this command to delete all sessions that have expired. Refer to `Django's documentation on clearsessions`_ for more detail.

	.. _`Django's documentation on clearsessions`: https://docs.djangoproject.com/en/stable/topics/http/sessions/#clearing-the-session-store


Analytics gathering
~~~~~~~~~~~~~~~~~~~~~

.. index::
   single: awx-manage; data collection
   single: awx-manage; analytics gathering

Analytics are off by default (``INSIGHTS_TRACKING_STATE`` is ``False``). Nothing is sent anywhere unless an administrator turns it on and configures the credentials. To see what would be collected without sending it, gather it locally:

::

    $ awx-manage gather_analytics --dry-run

``--dry-run`` works while analytics are disabled, and ``--since`` and ``--until`` (ISO dates) limit the period. ``--ship`` does the same and then sends the result to the analytics service that Belfry inherited from AWX (a Red Hat service); it does nothing while analytics are disabled and cannot be combined with ``--dry-run``.

To count the unique hosts automated over a period, for example in a disconnected environment, use:

::

    awx-manage host_metric [--since YYYY-MM-DD] [--json | --csv] [--tarball] [--rows_per_file N]

All options are optional. ``--json`` and ``--csv`` select the output format (and optionally the table, ``host_metric`` or ``host_metric_summary_monthly``), ``--tarball`` packages CSV files into a tar archive, and ``--rows_per_file`` splits the output into chunks.
