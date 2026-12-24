.. _ag_capacity:

Capacity
========

.. index::
   single: capacity
   single: forks

Belfry limits how many jobs run at the same time with a capacity system measured in *forks*. A job has an *impact* that is subtracted from the capacity while the job runs. A job starts only when there is enough capacity; otherwise it stays ``pending`` and its ``job_explanation`` says *This job is not ready to start because there is not enough available capacity.*

On Kubernetes two places have capacity:

- the **control plane**: the task pods (instances in the group ``controlplane``) control every job, whatever group the job runs in;
- the **instance group the job runs in**: for the default container group ``default`` (and every other container group) the limits are the fields ``max_forks`` and ``max_concurrent_jobs``; see :ref:`ag_ext_exe_env`.

Impact of a job
---------------

For a job that runs a playbook the impact is the lower of the number of hosts in the inventory and the ``forks`` of the job (5 if ``forks`` is 0), plus 1 for the Ansible parent process. A job with 5 or more hosts and the default 5 forks has an impact of 6. A sliced job counts the hosts of its slice only, and a job started by a callback counts two hosts. An inventory update has an impact of 1; a project update that only checks the project has 0 and one that updates it has 1.

Every job also takes a fixed *control impact* from the control plane: ``AWX_CONTROL_NODE_TASK_IMPACT`` (default 1). Raise it to throttle the number of jobs that the task pods control at the same time, for example when the pods run out of CPU or memory because of the job events that many jobs produce. This is the usual way to protect the control plane when most jobs run in a container group, which has no capacity limit unless you set ``max_forks``.

Capacity of an instance
-----------------------

The capacity of a task pod is derived from its CPU and memory:

CPU-based capacity
   ``cpus * SYSTEM_TASK_FORKS_CPU`` (default ``4`` forks per CPU).

Memory-based capacity
   ``(memory in MB - reserved) / SYSTEM_TASK_FORKS_MEM`` (default ``100`` MB per fork), at least 1. On Kubernetes nothing is reserved; outside Kubernetes 2 GB is.

The instance capacity lies between the lower and the higher of the two values, as set by the *capacity adjustment* of the instance, a number between 0 and 1 (default 1): ``lower + (higher - lower) * adjustment``. With 1 the higher value is used. A disabled instance and a hop node have capacity 0.

The operator sets ``SYSTEM_TASK_ABS_CPU`` and ``SYSTEM_TASK_ABS_MEM`` from the resource *limits* of the task container (``task_resource_requirements`` of the ``AWX`` resource), and ``JOB_EVENT_WORKERS`` from the CPU limit when that is more than 4. The capacity therefore follows the limits that you set for the task pod, and not the size of the node. Without limits the CPU and memory of the node are used, which is usually much too high; set limits on the task container.

The capacity of a container group is its ``max_forks`` (0 means no limit).

If only one instance can take a job, Belfry lets the job run even when it would exceed the capacity, so that an under-provisioned system does not block all jobs.

See the capacity
----------------

``GET /api/v2/instance_groups/`` and ``GET /api/v2/instances/`` show ``capacity``, ``consumed_capacity`` and ``percent_capacity_remaining``. The metrics at ``/api/v2/metrics/`` show the same per instance (see :ref:`ag_metrics`). If jobs stay pending, see :ref:`ag_troubleshooting`.
