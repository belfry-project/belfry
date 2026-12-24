.. _ug_teams:

Teams
=====

.. index::
   single: teams

A :term:`Team` is a group of users in one organization. Teams make it simple to give the same access to many people: assign a role to the team instead of to each user.

To open the Teams list, click **Teams** under **Access Management** in the navigation. You can filter and sort the list. Open a team by clicking its name.

.. _ug_team_create:

Create a team
-------------

1. Click **Create team**.

2. Fill in the form:

   - **Name** (required).
   - **Organization** (required): the organization the team belongs to. The organization of a team cannot be changed later.
   - **Description**.

3. Click **Create team**.

Belfry opens the team. Use **Edit team** to change it and **Delete team** to remove it. A team page has the tabs **Details**, **Users** and **Roles**.

.. index::
   pair: teams; users

Users of a team
---------------

The **Users** tab lists the users that have a role on the team, with their roles. You can filter by username and role name.

To add users, the users must exist already (see :ref:`ug_users_create`):

1. Click **Add users**. A wizard opens.
2. **Select user(s)** and click **Next**.
3. **Select roles to apply** and click **Next**. Use the team member role to make the users members. Other roles on the team, such as the team admin role, give them more rights on the team.
4. **Review** the choices and confirm.

To remove users, select the row and use **Remove role**, or select several rows and use **Remove users**. Belfry asks you to confirm.

.. _ug_teams_permissions:

Roles of a team
---------------

.. index::
   pair: teams; permissions
   pair: teams; roles

The **Roles** tab lists the roles the team has on resources, with the resource name, the type and the role. You can filter by resource name, resource type and role name. Every user in the team has these roles.

Add roles on this tab, or from the access tabs of the resources themselves.

To add roles to the team:

1. Click **Add roles**. A wizard opens.
2. **Select a resource type** and click **Next**.
3. **Select resources** and click **Next**.
4. **Select roles to apply** and click **Next**. The roles on offer depend on the resource type.
5. **Review** the choices and confirm.

To remove a role, select the row and use **Remove role**. Belfry asks you to confirm. See :ref:`rbac-ug` for the roles that exist.
