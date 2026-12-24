.. _ag_management_jobs:

Management jobs (cleanup)
=========================

.. index::
   single: management jobs
   single: cleanup

Management jobs remove old data so that the database does not grow without limit. There are three, which are *system job templates* in the API (``/api/v2/system_job_templates/``):

``Cleanup Job Details`` (``cleanup_jobs``)
   Removes the jobs, ad hoc commands, project and inventory updates, workflow jobs, management jobs and notifications that are older than ``days`` days, with their job events. Jobs that are pending, waiting or running are not removed, nor is the current or last update of a project or inventory source.

``Cleanup Activity Stream`` (``cleanup_activitystream``)
   Removes activity stream entries older than ``days`` days.

``Cleanup Expired Sessions`` (``cleanup_sessions``)
   Removes expired browser sessions from the database. It has no variables.

Belfry creates these templates, each with a weekly schedule that is on: ``Cleanup Job Details`` every Sunday with ``days`` of 120, ``Cleanup Activity Stream`` every Tuesday with 355, and ``Cleanup Expired Sessions`` every week. Look at them, and shorten the periods if the database grows too fast.

Run one now
-----------

Launch a management job through the API with the number of days in the variables. Only ``days`` (an integer of 0 or more) is accepted for the first two:

.. code-block:: bash

   curl -u admin https://belfry.example.com/api/v2/system_job_templates/
   curl -u admin -X POST -H 'Content-Type: application/json' \
     -d '{"extra_vars": {"days": 30}}' \
     https://belfry.example.com/api/v2/system_job_templates/<id>/launch/

Change the schedule of a job in ``/api/v2/system_job_templates/<id>/schedules/``; the variable ``days`` goes in the ``extra_data`` of the schedule. Schedules use UTC, so a job that runs at a fixed local time moves by an hour when summer time starts or ends. Notifications of a management job (``/api/v2/system_job_templates/<id>/notification_templates_*``) work like those of other templates.

From the command line
---------------------

The same commands can be run in a task pod, which is handy to see what would be removed:

.. code-block:: bash

   awx-manage cleanup_jobs --days=90 --dry-run
   awx-manage cleanup_activitystream --days=90 --dry-run

``cleanup_jobs`` can be limited with ``--jobs``, ``--ad-hoc-commands``, ``--project-updates``, ``--inventory-updates``, ``--management-jobs``, ``--notifications`` and ``--workflow-jobs`` (without any of them all kinds are cleaned) and ``--batch-size``. Without a ``--dry-run`` the data is removed for good. See also :doc:`../rest_api/awx-manage`.

Belfry has no API tokens, so there is no cleanup job for expired tokens. If your database has the old *Cleanup Expired OAuth 2 Tokens* job from AWX, an upgrade removes it.
