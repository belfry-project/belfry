.. _ug_job_capacity:

Job capacity
============

.. index::
   single: capacity
   single: job capacity

This page explains how Belfry decides how many jobs an instance can run, and what a job costs. Capacity is counted in *forks*.

Belfry works out the capacity of an instance from the memory and the CPU it has, and works out the *impact* of each job from its forks. A job can start on an instance only if the instance has enough capacity left. If the instance group has only one instance, Belfry lets a job start even when this goes over the capacity, so that jobs do not wait forever on a small system.

Instance groups, not single instances, are assigned to organizations, inventories and job templates. An instance can be in more than one group. The load of a job on one instance therefore also reduces the capacity of the other groups that contain that instance. Capacity and impact are not a simple sum over jobs and instances.

For sliced jobs and their impact on capacity, see :ref:`ug_job_slice_execution`.

How capacity is calculated
--------------------------

An instance has two capacity values:

- ``mem_capacity``, based on its memory
- ``cpu_capacity``, based on its CPU cores

Memory-based capacity
~~~~~~~~~~~~~~~~~~~~~

Belfry assumes that a fork uses about 100 MB of memory. It also keeps 2 GB for the other Belfry services on the node. The formula is:

.. code-block:: none

   (memory in MB - 2048) / memory per fork

For example, an instance with 4 GB of memory has ``(4096 - 2048) / 100``, about 20 forks. On Kubernetes the 2 GB are not deducted.

You can change the memory per fork with the setting (or environment variable) ``SYSTEM_TASK_FORKS_MEM``. The default is ``100``.

CPU-based capacity
~~~~~~~~~~~~~~~~~~

Many Ansible workloads are limited by CPU. The default is 4 forks per CPU core:

.. code-block:: none

   cores * forks per core

For example, 4 cores give ``4 * 4 = 16`` forks. You can change the number of forks per core with the setting (or environment variable) ``SYSTEM_TASK_FORKS_CPU``. The default is ``4``.

Capacity adjustment
~~~~~~~~~~~~~~~~~~~

The capacity of an instance is a value between its CPU-based and its memory-based capacity. The instance field **Capacity adjustment** is a number from 0.0 to 1.0 that sets where in between:

- ``1.0`` (the default) uses the larger of the two values. In the examples above this is 20 forks.
- ``0.0`` uses the smaller value, 16 forks in the examples.
- ``0.5`` is halfway, which is 18 forks:

.. code-block:: none

   16 + (20 - 16) * 0.5 = 18

To change this value, click **Instances** under **Infrastructure** and use the **Capacity adjustment** slider of the instance, or click **Edit instance**. The instance details show the resulting **Forks**, the **Used capacity**, and the **Running jobs**. You can also disable an instance with **Enabled**, so that no new jobs run on it. Hop nodes have no capacity.

The capacity of an instance group is the sum of the capacity of its instances. A container group has no instances. Its capacity is its **Max forks** value.

Capacity impact of jobs
-----------------------

A fork is one connection that Ansible keeps open to a host. The default for Ansible is 5 forks. If the inventory has fewer hosts than forks, Belfry only counts one fork for each host. Belfry always adds 1 for the parent Ansible process. A playbook with 5 forks that runs against 5 hosts has an impact of 6.

The impact depends on the job type:

- Jobs and ad hoc commands: the number of forks (but not more than the number of hosts), plus 1. If a job template has no forks value, Belfry assumes 5.
- Inventory updates: 1
- Project updates that only check for changes: 1. Project updates that run the project: 0
- System jobs: 5
- Workflow jobs: 0

A job template can have at most the number of forks set in **Settings** > **Job**, **Maximum number of forks per job** (200 by default). A value of 0 removes the limit. Do not set more forks than your instances can run. If a playbook uses 1000 forks but no instance has that capacity, the instances are too small and jobs may run out of memory or CPU.

Control node impact
~~~~~~~~~~~~~~~~~~~

An instance that controls a job also pays for it. The setting ``AWX_CONTROL_NODE_TASK_IMPACT`` (default ``1``) is the capacity a control or hybrid node uses for each job it controls, whatever the job type. It is added to the execution impact when the same node also runs the job.

Examples with the default value of 1:

- A job on a hybrid node, with 1 fork and enough hosts, costs 1 (parent process) + 1 (fork) + 1 (control) = 3.
- A job in a container group costs only the control impact on the controlling node, which is 1.

Raise the value if you see too much CPU or memory use on the control nodes. This limits how many jobs run at the same time. This is useful with container groups, which have no capacity limit of their own unless you set one.

Limits on instance groups
-------------------------

By default, only instances have capacity, and Belfry counts the capacity that each instance uses. An instance group can also have its own limits:

- **Max concurrent jobs**: the maximum number of jobs that run at the same time on the group.
- **Max forks**: the maximum number of forks used by all running jobs of the group together.

``0`` means no limit. See :ref:`ug_instance_groups`.

These limits are most useful for container groups. A container group has no instances, so without a limit Belfry would start any number of pods. To find a good value, use the resources of your cluster and the pod spec. If a job pod requests 100 MB of memory and your cluster has 8 GB of memory for jobs, you can run about 81 pods at once (``8 * 1024 / 100``). You can also count forks: with the 100 MB per fork assumption, 81 forks fit. Setting **Max forks** to 81 allows for example 40 jobs with 1 fork each (impact 2 each), or 2 jobs with 39 forks each.

You can use the limits on any group. For example, to run at most 10 copies of one job template at a time, put it on its own instance group and set **Max concurrent jobs** to 10.
