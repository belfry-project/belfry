.. _ag_ext_exe_env:

Instance groups and container groups
====================================

.. index::
   pair: instance; groups
   pair: container; groups

An instance group is a pool that jobs are assigned to. There are two kinds:

- An **instance group** is a set of instances. On Kubernetes, every task pod of the ``AWX`` resource registers itself as an instance when it starts. These control instances run the scheduling and the job event processing; they do not run the playbooks themselves unless you have added execution nodes to the mesh.
- A **container group** has no instances. For every job Belfry creates a pod in a Kubernetes namespace, runs the job there and deletes the pod afterwards. The pod only exists for the duration of the job, so every job has a clean environment.

For the execution environment images that jobs run in, see the `Belfry guide on execution environments <https://belfry-project.github.io/docs/execution-environments/>`_.

The ``controlplane`` and ``default`` groups
-------------------------------------------

When a task pod starts on Kubernetes it creates two groups if they do not exist yet:

``controlplane``
   An instance group with the task pods. It only does control work: jobs are not assigned to it on Kubernetes.

``default``
   A *container group*. Jobs that have no other instance group run here, as pods in the namespace of Belfry. Its pod spec, ``max_forks`` and ``max_concurrent_jobs`` start from the settings ``DEFAULT_EXECUTION_QUEUE_POD_SPEC_OVERRIDE``, ``DEFAULT_EXECUTION_QUEUE_MAX_FORKS`` and ``DEFAULT_EXECUTION_QUEUE_MAX_CONCURRENT_JOBS`` (both limits are 0, no limit, by default).

Both groups always exist: they cannot be deleted (the names come from ``DEFAULT_CONTROL_PLANE_QUEUE_NAME`` and ``DEFAULT_EXECUTION_QUEUE_NAME``).

Which group a job uses
----------------------

An instance group can be assigned to a job template, an inventory and an organization. A job collects the groups in this order and tries them in that order:

1. the job template,
2. the inventory,
3. the organization.

If none of them has a group, the job uses the global group ``default``. If there are groups and all of them are full, the job stays ``pending`` until capacity is free; it does not fall back to ``default`` unless ``default`` is one of the groups. Assign ``default`` to the inventory or organization to make it the last resort.

*Prevent Instance Group Fallback* (``prevent_instance_group_fallback``) on a job template or inventory stops the collection there: the groups of the later resources in the list (inventory and organization, or only the organization) are not added.

Policies for instance groups
----------------------------

Three fields of an instance group put instances in the group automatically as they register:

``policy_instance_percentage``
   A number between 0 and 100. The group keeps at least this percentage of all instances.

``policy_instance_minimum``
   The group keeps at least this number of instances.

``policy_instance_list``
   A fixed list of instance names that are always in the group.

``policy_instance_percentage`` and ``policy_instance_minimum`` both set a minimum; the rule that puts more instances in the group wins. To keep an instance out of all policy-managed groups, set ``managed_by_policy`` of the instance to ``false`` and list it in the ``policy_instance_list`` of the groups it should be in.

Limiting a group
----------------

Two fields limit how much a group can do, regardless of the capacity of its instances. ``0`` means no limit.

``max_concurrent_jobs``
   The maximum number of jobs that run at the same time in the group.

``max_forks``
   The maximum number of forks (see :ref:`ag_capacity`) used by all jobs in the group together.

With ``max_concurrent_jobs: 10`` and ``max_forks: 50``, ten jobs of 5 forks run at the same time and an eleventh job waits; two jobs of 20 forks leave room for a third job of at most about 10 forks.

For a container group these limits matter most, because Belfry does not know how many pods the namespace or the cluster can run. The capacity of a container group is its ``max_forks``. Every job pod gets the same resource requests, whatever its ``forks`` value, so set ``max_forks`` to keep too many jobs from running together on the cluster.

Manage groups through the API
-----------------------------

Only system administrators can create instance groups, with ``POST /api/v2/instance_groups/``. Add an instance to a group with ``POST /api/v2/instance_groups/<id>/instances/`` and body ``{"id": <instance id>}``. The group's ``capacity``, ``consumed_capacity`` and ``percent_capacity_remaining`` show the current load.

The operator sets ``AWX_AUTO_DEPROVISION_INSTANCES``, so a task pod that disappears (for example after scaling the task deployment down) is removed from the list of instances automatically, after Belfry has marked it lost and reaped its jobs. To remove an instance by hand, run ``awx-manage deprovision_instance --hostname=<instance name>`` from a running pod. To remove an instance group that is no longer used, delete it through the API or run ``awx-manage unregister_queue --queuename=<name>``.

Container groups
----------------

A container group needs

- a namespace to run the job pods in,
- a service account in that namespace that may create, watch and delete pods,
- a credential of the type *OpenShift or Kubernetes API Bearer Token* with the API URL of the cluster, the token of the service account and the CA certificate of the cluster.

An example of the service account and its role (change the names and the namespace):

.. code-block:: yaml

   apiVersion: v1
   kind: ServiceAccount
   metadata:
     name: containergroup-service-account
     namespace: containergroup-namespace
   ---
   kind: Role
   apiVersion: rbac.authorization.k8s.io/v1
   metadata:
     name: role-containergroup-service-account
     namespace: containergroup-namespace
   rules:
     - apiGroups: [""]
       resources: ["pods", "pods/log", "pods/attach"]
       verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
   ---
   kind: RoleBinding
   apiVersion: rbac.authorization.k8s.io/v1
   metadata:
     name: role-containergroup-service-account-binding
     namespace: containergroup-namespace
   subjects:
     - kind: ServiceAccount
       name: containergroup-service-account
       namespace: containergroup-namespace
   roleRef:
     kind: Role
     name: role-containergroup-service-account
     apiGroup: rbac.authorization.k8s.io

Since Kubernetes 1.24 a service account has no token secret of its own. Create a token for it, for example a long-lived one with a ``Secret`` of type ``kubernetes.io/service-account-token`` annotated with ``kubernetes.io/service-account.name: containergroup-service-account``, and use the ``token`` and ``ca.crt`` entries of that secret in the credential.

If the execution environment image is in a private registry and has a *Container Registry* credential in Belfry, the job pod needs an image pull secret, and the service account must be allowed to create secrets in the namespace. If you do not want that, create the ``imagePullSecret`` yourself and name it in the pod spec, and do not add a credential to the execution environment.

The default pod spec
~~~~~~~~~~~~~~~~~~~~

Belfry uses a default pod spec: a pod in the namespace that Belfry itself runs in (``AWX_CONTAINER_GROUP_DEFAULT_NAMESPACE``), with the service account ``default`` (without a mounted token), a soft anti-affinity so that job pods spread over nodes, and one container ``worker`` that runs ``ansible-runner worker`` with the execution environment image and requests of 250m CPU and 100Mi memory. The *Custom pod spec* (field ``pod_spec_override``) of the container group is YAML or JSON that is merged on top of this default. You can use it to set the namespace, ``imagePullSecrets``, resource limits, node selectors, tolerations or ``hostAliases``.

.. note::

   A custom pod spec that names the image or other values of the default can stop picking up changes of the default after an upgrade. Override only what you need, normally the namespace.

Failures
~~~~~~~~

If the Kubernetes API answers that the resource quota of the namespace is exceeded, the job stays ``pending`` and Belfry tries again. A pod that does not start within ``AWX_CONTAINER_GROUP_POD_PENDING_TIMEOUT`` (default two hours) fails the job. Other API errors, for example missing permissions, are shown in the job's *Error Details* (``result_traceback``), such as ``Error creating pod: pods is forbidden``.

Limits and quotas for the job pods are set in Kubernetes: a ``LimitRange`` or ``ResourceQuota`` in the namespace, or ``resources`` in the pod spec.
