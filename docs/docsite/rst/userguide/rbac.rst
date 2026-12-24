.. _rbac-ug:

Role-based access control
=========================

.. index::
   single: role-based access controls
   pair: security; RBAC

Role-based access control (RBAC) decides what each user can see and do in Belfry. Administrators give users and teams roles on resources such as inventories, projects and job templates. Credentials can be used by people who have the right role without them ever seeing the secret.

How it works
------------

.. index::
   single: roles
   single: role definitions

Three things work together:

- A **role** is a named set of permissions on one kind of resource. The permissions are things like **View**, **Change**, **Delete**, **Use**, **Execute** or **Update**. The API calls a role a role definition.
- A **resource** is the thing the role applies to. A role is assigned either on a single resource (for example one job template) or on an organization. A role on an organization applies to all resources of the permitted kinds in that organization, including ones created later.
- An **assignment** gives a role to a user or to a team, on one resource. Everyone in a team has the roles of the team.

A user can do something when any of the user's roles, directly or through teams, allows it. Roles only add permissions. There are no deny rules.

Some rules the server enforces:

- A role that has any permission on a resource must include **View**. A role that includes **Delete** must also include **Change**.
- A team can be given roles on resources. The system auditor role cannot be given to a team.
- The **Organization Admin** role cannot be given to a team.

System-wide access
------------------

.. index::
   pair: RBAC; system administrator
   pair: RBAC; system auditor

Two kinds of user have access that is not tied to a resource. You choose the kind in the **User type** field of the user form. See :ref:`ug_users_create`.

- **System administrator** (also called superuser): full read and write access to everything. Only system administrators can create or change system administrators and system auditors.
- **System auditor**: read-only access to everything. An auditor can see all objects and cannot run or change anything. This is also useful for a service account that reads information through the API.

The auditor type is stored as the internal role **Platform Auditor**. It can only be given to users.

Built-in roles
--------------

.. index::
   single: built-in roles

Belfry creates these roles for you. Built-in roles cannot be edited or deleted. In the list on the **Roles** page they are marked **Built-in**.

Roles on a single resource:

- ``<Kind> Admin``: all permissions on one resource, except creating new ones. There is one for every kind: Credential, ExecutionEnvironment, Inventory, InstanceGroup, JobTemplate, NotificationTemplate, Project, Team and WorkflowJobTemplate.
- ``Credential Use``, ``Inventory Use``, ``Project Use``, ``InstanceGroup Use``: may use the resource in a job template or other resource, and see it.
- ``Inventory Adhoc``: may run ad hoc commands against the inventory.
- ``Inventory Update``, ``Project Update``: may start a sync of the inventory sources or the project.
- ``JobTemplate Execute``, ``WorkflowJobTemplate Execute``: may launch the template.
- ``WorkflowJobTemplate Approve``: may approve or deny the approval steps of the workflow.
- ``Team Member``: is a member of the team.

Roles on an organization:

- ``Organization Admin``: all permissions on the organization and on everything in it.
- ``Organization Audit``: may view everything in the organization.
- ``Organization Execute``: may launch all job templates and workflow job templates in the organization.
- ``Organization Approval``: may approve workflow steps in the organization.
- ``Organization Member``: is a member of the organization.
- ``Organization <Kind> Admin``: all permissions, including creating new ones, on all resources of one kind in the organization. For example ``Organization Project Admin`` or ``Organization JobTemplate Admin``. There is one for Credential, ExecutionEnvironment, Inventory, JobTemplate, NotificationTemplate, Project and WorkflowJobTemplate.

Creating a resource
~~~~~~~~~~~~~~~~~~~

When a user creates a resource, for example a project, Belfry gives that user a creator role on it, so the user can work with the new object (change, delete, use, execute, update, approve, as far as they apply to that kind). To be allowed to create it in the first place, the user needs an organization role that includes the **Add** permission for that kind, such as ``Organization Project Admin``.

Credentials
~~~~~~~~~~~

The **Use** permission on a credential lets a user attach it to a job template without being able to read the secret. Secret values are never shown again after they are saved.

Roles page
----------

.. index::
   pair: RBAC; roles page

Click **Roles** under **Access Management** to see all roles. The list has the columns **Name**, **Description**, **Created** and **Editable**, and you can filter it by name and by editability (**Editable** or **Built-in**). Expand a row, or open the role, to see its content type and its permissions.

To assign roles, use the **Roles** tab of a user or a team, or the **User Access** and **Team Access** tabs of a resource. The Roles page itself does not assign roles.

Create a custom role
~~~~~~~~~~~~~~~~~~~~

In the UI, only system administrators can create, edit and delete roles. Use a custom role when none of the built-in roles has the permissions you need.

1. On the **Roles** page, click **Create role**.

2. Fill in the form:

   - **Name** (required).
   - **Description**.
   - **Content type** (required): what the role applies to. The choices are Credential, Execution environment, Instance group, Inventory, Job template, Notification template, Organization, Project and Workflow job template. The content type cannot be changed later.
   - **Permissions** (required): the permissions in the role. The choices depend on the content type. Choose **Organization** to give permissions on many kinds of resources inside an organization.

3. Click **Create role**.

The server checks the selection and shows an error when it is not allowed, for example when **View** is missing.

To change a custom role, select **Edit role** and click **Save role**. The content type is fixed. To remove it, use **Delete role** or select several roles and use **Delete selected roles**. Built-in roles show these actions as disabled.

If you change a role, the change applies to everyone who has it.

Permissions by content type
~~~~~~~~~~~~~~~~~~~~~~~~~~~

The permissions in the **Permissions** field are:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Content type
     - Permissions
   * - Credential
     - Use, Change, Delete, View
   * - Execution environment
     - Change, Delete, View
   * - Instance group
     - Use, Change, Delete, View
   * - Inventory
     - Use, Ad hoc, Update, Change, Delete, View
   * - Job template
     - Execute, Change, Delete, View
   * - Notification template
     - Change, Delete, View
   * - Project
     - Update, Use, Change, Delete, View
   * - Workflow job template
     - Execute, Approve, Change, Delete, View
   * - Organization
     - Member, Audit, Change, Delete and View on the organization, plus Add, Change, Delete and View on the resources in it (projects, inventories, credentials, job templates, workflow job templates, notification templates, execution environments), the special permissions of those kinds (Use, Update, Ad hoc, Execute, Approve), and Member, Add, Change, Delete and View on teams.

The UI calls notification templates notifiers in its menus. In this form the content type is named Notification template.

Assign roles
------------

.. index::
   pair: RBAC; assigning roles

There are two ways to assign roles.

**From a user or team.** Open the user or team, select the **Roles** tab and click **Add roles**. A wizard asks for a resource type, the resources and the roles to apply. See :ref:`ug_users_permissions` and :ref:`ug_teams_permissions`.

**From a resource.** Resources have a **User Access** tab and a **Team Access** tab: credentials, execution environments, instance groups, inventories, job templates, notifiers, projects and workflow job templates. Organizations have **Users Access** and **Teams Access**. Click **Add roles**, select the users or teams, then the roles, then review. Select a row and use **Remove role** to take a role away.

Teams
~~~~~

A team has the role ``Team Member`` for its members. Users that are in a team inherit every role the team has. Manage team members on the **Users** tab of the team. See :ref:`ug_teams`.

The REST API
------------

The roles, and the assignments of roles to users and teams, are available in the REST API:

- ``/api/v2/role_definitions/`` lists and manages roles.
- ``/api/v2/role_user_assignments/`` lists and manages role assignments for users.
- ``/api/v2/role_team_assignments/`` lists and manages role assignments for teams.

For example, to list the roles teams have on one job template:

.. code-block:: none

   GET /api/v2/role_team_assignments/?object_id=<template_id>&content_type__model=jobtemplate

The role name of each assignment is in ``summary_fields.role_definition.name``. To take a role away, send ``DELETE`` to ``/api/v2/role_team_assignments/<id>/``. To give a role, send ``POST`` to the same list with the ``team``, ``role_definition`` and ``object_id``.

The older ``/api/v2/roles/`` endpoints still work for compatibility. They map to the built-in roles above.

Administrators can disable custom roles with the file-based setting ``ANSIBLE_BASE_ALLOW_CUSTOM_ROLES = False``.
