.. _ug_glossary:

Glossary
========

.. index::
   single: glossary

.. glossary::

    Ad hoc command
        A single Ansible module run against the hosts of an inventory, without a playbook. For example, rebooting 50 machines. Anything you can do with an ad hoc command can also be done with a playbook.

    Check mode
        Running a playbook with Ansible's ``--check`` option. Nothing is changed on the remote systems. Ansible only reports what it would change. It does not take unexpected failures into account, so it is not a replacement for a staging environment.

    Container group
        A type of :term:`Instance Group` that describes how to start a pod in a Kubernetes or OpenShift cluster to run a job. The pods are created when needed and exist only while the job runs.

    Credential
        Authentication details that Belfry uses to run jobs against machines, to sync inventory sources and to fetch project content from a version control system.

    Distributed job
        See :term:`Sliced Job`.

    Facts
        Information that Ansible discovers about a remote host, such as its operating system or network interfaces. Facts can be used in playbooks and templates like variables.

    Forks
        The number of remote hosts that Ansible works with in parallel. You can set it on a job template.

    Group
        A set of hosts in an inventory that can be addressed together. An inventory can contain many groups.

    Host
        A machine that Belfry manages, such as a physical or virtual server or another device. Hosts belong to an inventory.

    Instance Group
        A group of instances on which jobs can run. Instance groups let you group instances by policy.

    Inventory
        A collection of hosts against which jobs can be launched.

    Inventory source
        A source from which an inventory gets its groups, hosts and variables automatically, for example a cloud service, a file in a project or another inventory plugin.

    Job
        One of the tasks Belfry runs in the background. It is usually the run of a job template, which is a run of an Ansible playbook. Other kinds of job are inventory syncs, project syncs and management jobs.

    Job slice
        See :term:`Sliced Job`.

    Job template
        A playbook together with the settings needed to run it.

    Node
        A machine that takes part in the Belfry cluster or mesh. Each node is an instance. The execution node is the node where a job runs.

    Notification
        A message that Belfry sends when something happens, for example when a job fails. A notifier defines how and where the message is sent.

    Notifier
        A saved configuration for sending notifications, with a name, a description and a type such as email, Slack or webhook. The REST API calls it a notification template.

    Organization
        A logical collection of users, teams, projects, inventories and other resources. It is the highest level in the Belfry object hierarchy.

    Organization administrator
        A user who has the Organization Admin role on an organization. The user can manage the resources of the organization and give roles to other users there.

    Playbook
        An Ansible file that lists the plays and tasks to run on a set of hosts.

    Policy
        Rules that decide how an instance group behaves and which instances belong to it.

    Project
        A collection of Ansible playbooks, taken from a source control repository or from a local path.

    Role
        A named set of permissions on a resource or on an organization. Roles are given to users and teams. See :ref:`rbac-ug`. (This is different from an Ansible role, which is a reusable unit of playbook content.)

    Schedule
        The dates and times at which a job runs automatically.

    Sliced Job
        A job that Belfry splits into several smaller jobs, called slices. Each slice runs against part of the inventory. See :ref:`ug_job_slice`.

    Superuser
        A user with the type System administrator. A superuser can see and change every object in Belfry, whatever organization it belongs to.

    Survey
        A list of questions a job template asks when it is launched. The answers become variables for the job.

    System auditor
        A user who can see everything in Belfry but cannot run or change anything.

    Team
        A group of users in an organization. Teams make it easy to give the same roles to many users.

    User
        A person who signs in to Belfry, with a type and roles that decide what the user can do.

    Webhook
        A request that one application sends to another when something happens. Belfry can receive webhooks from source control hosts to start job templates and workflow job templates. A notifier of type webhook sends one.

    Workflow job template
        A set of job templates, project syncs, inventory syncs and other nodes that are linked together and run as one unit.
