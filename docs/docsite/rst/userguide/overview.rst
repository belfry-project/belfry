.. _overview:

Overview
========

.. index::
   pair: overview; features

Belfry is a web interface and REST API for running Ansible.
It is a community continuation of AWX.
You store your automation in Belfry as resources, control who may use them, and run them as jobs.
Belfry keeps the output and the history of every job and records who changed what.

What you can do with Belfry
---------------------------

- Run playbooks from a project against the hosts of an inventory, with stored credentials, and watch the output while the job runs.
- Define job templates, so that others can run a playbook with fixed settings, and ask for some settings at launch.
- Run a single playbook of a project directly, without a job template, and save such a job as a job template afterwards. See :ref:`api_launch_playbook`.
- Combine job templates, project updates, inventory updates and approval steps into workflows. See :ref:`ug_workflows`.
- Run jobs on a schedule, or start them from a webhook of your source control system.
- Import hosts from other systems with inventory sources, and search hosts by their cached facts. See :ref:`api_fact_search`.
- Show everything known about one host on its **Overview** tab. See :ref:`api_host_overview`.
- Send notifications about job results.
- Give users and teams exactly the permissions they need with role-based access control. See :ref:`rbac-ug`.
- Do everything that the user interface does through the REST API. See :ref:`api_start`.

How resources fit together
--------------------------

.. index::
   single: resource hierarchy

An **organization** is the highest level object that groups other resources.
These resources belong to an organization:

- **Users** and **teams**. A team is a group of users, and roles can be given to a team instead of to each user.
- **Projects**, which hold playbooks.
- **Inventories**, which hold **hosts** and **groups** of hosts.
  An inventory can also have **inventory sources** that import hosts.
- **Credentials**, which hold secrets such as passwords and keys. Each credential has a **credential type**.
- **Job templates** and **workflow job templates**.
- **Notifiers**.

A **job template** points to a project and a playbook in it, an inventory, and optionally credentials.
When you launch a job template, Belfry creates a **job**.
A job runs in an **execution environment**, a container image that holds Ansible and its dependencies, on an **instance** of the Belfry cluster.
Instances are placed in **instance groups**, and instance groups can be set on organizations, inventories and job templates.

A **schedule** belongs to a job template, a project, an inventory source or a management job, and creates jobs at the times you set.

**Roles** connect users and teams to resources.
A role gives the right to see, use, run or administer one resource, and some roles apply to all resources of an organization.
Superusers can do everything, and system auditors can see everything but change nothing.

Instances, instance groups and credential types do not belong to an organization, and only superusers can create them.
Execution environments can belong to an organization or be available to all.
