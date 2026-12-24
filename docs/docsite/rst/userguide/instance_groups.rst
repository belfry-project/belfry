.. _ug_instance_groups:

Instance groups
===============

.. index::
   single: instance groups

An instance group is a named set of instances in a clustered installation. You assign instance groups to organizations, inventories, job templates and playbook runs of a project, and Belfry runs the jobs on the instances of those groups. Policies decide which instances join a group automatically.

Click **Instance Groups** under **Infrastructure** in the navigation to see the groups. The list shows the capacity and the running jobs of each group. See :ref:`ug_job_capacity` to understand the capacity values.

Belfry has two groups from the start:

- ``controlplane`` runs the control tasks, such as project updates.
- ``default`` runs the jobs, unless you assign other groups.

You cannot rename or delete these two groups.

An instance group is either an *instance group* of nodes in your cluster or a *container group*, where each job runs in its own pod in a Kubernetes or OpenShift cluster. Only superusers can create instance groups.

.. _ug_instance_groups_create:

Create an instance group
------------------------

.. index::
   pair: instance groups; creating

1. Click **Instance Groups** under **Infrastructure** and click **Create group**, then **Create instance group**.

2. Fill in the form:

   - **Name** (required): must be unique.
   - **Policy instance minimum**: the minimum number of instances that Belfry automatically assigns to this group when new instances come online.
   - **Policy instance percentage**: the minimum percentage of all instances that Belfry automatically assigns to this group when new instances come online.
   - **Max concurrent jobs**: the maximum number of jobs that run at the same time on the group.
   - **Max forks**: the maximum number of forks used by all jobs that run at the same time on the group.

   The policy fields default to 0 and are not required. For **Max concurrent jobs** and **Max forks**, 0 means no limit.

3. Click **Create instance group**.

After the group is saved, its page has these tabs:

- **Details**: the values of the group, its **Used capacity**, and the **Credential** and **Pod spec override** of a container group.
- **Instances**: the instances in the group (not for container groups).
- **Team Access** and **User Access**: who has a role on the group. The roles are *Admin*, *Use* and *Read*.
- **Jobs**: the jobs that ran in this group.

Policies
~~~~~~~~

.. index::
   pair: instance groups; policies

Belfry applies the policies when instances come online or when a policy changes. It adds instances to a group until both the minimum number and the minimum percentage are reached.

Through the API you can also give an exact list of instances for a group (``policy_instance_list``). The form does not have this field.

Add instances to an instance group
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

1. Open the group and click the **Instances** tab.

2. Click **Associate instance**, select one or more instances and confirm.

The list then shows the instances of the group, with their status, node type, capacity adjustment and used capacity. To remove instances, select them and click **Disassociate instance**.

View the jobs of an instance group
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The **Jobs** tab lists the jobs that ran in the group, with status, name, type, the time they started and finished, and who started them.

Container groups
----------------

.. index::
   single: container groups
   pair: instance groups; container groups

A container group runs each job in a temporary pod in a Kubernetes or OpenShift cluster. The pod exists only while the job runs, so every job starts in a clean environment. The container group has no instances of its own.

1. Click **Instance Groups** under **Infrastructure**, click **Create group** and then **Create container group**.

2. Fill in the form:

   - **Name** (required)
   - **Credential**: a credential of the type *OpenShift or Kubernetes API Bearer Token* to log in to the cluster. See :ref:`ug_credentials_cred_types`. If you leave it empty, Belfry uses the service account of the pod it runs in.
   - **Max concurrent jobs** and **Max forks**: limits for the group. Set them. Without limits, Belfry starts any number of pods. See :ref:`ug_job_capacity`.
   - **Customize pod spec**: select it to edit the pod specification.
   - **Pod spec override**: a Kubernetes pod specification in YAML or JSON. Belfry merges it on top of the default specification, so you only enter what you want to change, for example the image or the namespace. ``automountServiceAccountToken`` cannot be set to true.

3. Click **Create container group**.

The default pod uses the default execution environment image, requests 250m of CPU and 100Mi of memory, and prefers nodes that do not run another job pod. The namespace is the one of the pod that Belfry runs in (``default`` if that is not known).

Use an instance group
---------------------

Instance groups are selected in the **Instance groups** field of an organization, an inventory, a job template, and in the form that runs a playbook directly from a project. See :ref:`ug_projects_launch_playbook`. When a job starts, Belfry builds a list of groups: first the groups of the job template, then those of the inventory, then those of the organization. Belfry tries them in that order and uses the first group that has capacity. If no group is set anywhere, the job runs in the ``default`` group (and ``controlplane``, when Belfry does not run on Kubernetes).
