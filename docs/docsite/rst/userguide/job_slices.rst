.. _ug_job_slice:

Job slicing
===========

.. index::
   single: job slice
   single: job splitting
   pair: job types; slice
   pair: job types; distributed

A sliced job is a distributed job. Use it to run a job across a very large number of hosts: Belfry runs several ``ansible-playbook`` runs, each on a part of the inventory, and spreads them over the cluster.

Normally Ansible runs a job from a single control instance. For jobs that do not need to orchestrate across hosts, job slicing lets Belfry distribute the work over several nodes of a cluster. You turn it on with the **Job slicing** field of a job template, which holds the number of slices (``job_slice_count`` in the API). When that number is greater than 1, launching the template creates a workflow job instead of a job. The workflow job has one node for each slice, and each node runs the template on its own part of the inventory. The hosts are divided evenly over the slices. When you launch a template through the API, the response is either a job (one slice) or a workflow job. The web UI opens the right page for either.

Job slice considerations
------------------------

Keep this in mind when you use job slicing:

- A sliced job creates a workflow job, and the workflow job creates the jobs.
- A sliced job consists of a job template, an inventory and a slice count.
- Belfry splits the inventory into as many parts as there are slices, and queues a playbook run for each part. The inventory that ``ansible-playbook`` receives is a smaller version of the original inventory with only the hosts of that slice. Jobs of a slice show their slice, for example slice 2 of 3, in the **Job slice** field of their details.
- The number of slices is never more than the number of hosts in the inventory. If you ask for 10 slices for an inventory of 4 hosts, Belfry creates 4 slices.
- The slice jobs follow the normal scheduling rules: forks, queuing when there is no capacity, and the choice of instance groups.
- A sliced job template with prompts or extra variables behaves like any other template. The variables and limit apply to all slices.
- The status of the workflow job of a sliced job is worked out like that of any workflow job: it fails if one of its slices fails.

.. warning::

   Do not slice a job that has to orchestrate across hosts, rather than only apply changes to each host on its own. Such a playbook can fail when it runs on only a part of the hosts. Belfry does not try to find out whether a playbook works as a sliced job.

.. _ug_job_slice_execution:

Job slice execution behavior
----------------------------

When a job is sliced, the slices can run on any node, and some may not run at the same time, for example when the cluster does not have enough capacity. While the slices run, the details of the workflow job show the slices that are running, with a link to the details of each.

A job template normally does not run several jobs at the same time, unless **Concurrent jobs** is selected (``allow_simultaneous`` in the API). Slicing is an exception: the slices of one sliced job are allowed to run at the same time, even if **Concurrent jobs** is not selected. A second launch of the sliced template waits until the first sliced job has finished, unless **Concurrent jobs** is selected. See :ref:`ug_JobTemplates` for the fields.

In the web UI you can work with sliced jobs like this:

- Launch a sliced job from a job template that has **Job slicing** set to more than 1. You can prompt for the number of slices.
- Cancel the whole workflow job, or one of its slice jobs.
- Relaunch the whole workflow job, or one slice job. A relaunch of a slice runs the same slice again.
- Open the workflow job to see the status of each slice.

.. _ug_job_slice_search:

Search job slices
-----------------

To find sliced jobs, use the search of the **Jobs** and **Templates** lists (see :ref:`ug_search`), or the API. With the API:

To list only slice jobs:

.. code-block:: none

   /api/v2/jobs/?job_slice_count__gt=1

To list only the workflow jobs that are the parent of slices:

.. code-block:: none

   /api/v2/workflow_jobs/?job_template__isnull=false

To list only the job templates that produce sliced jobs:

.. code-block:: none

   /api/v2/job_templates/?job_slice_count__gt=1
