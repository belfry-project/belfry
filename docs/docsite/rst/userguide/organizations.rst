.. _ug_organizations:

Organizations
=============

.. index::
   single: organizations

An :term:`Organization` is a logical collection of users, teams, projects, inventories and other resources. It is the highest level in the Belfry object hierarchy.

To open the Organizations list, click **Organizations** under **Access Management** in the navigation. The list shows all organizations you can see. You can filter and sort the list.

.. note::

   Belfry creates a default organization during installation.

From the list you can open an organization by its name, or use the row actions to edit or delete it. Select several rows to delete them together, or to add users to or remove users from the selected organizations.

.. _ug_organizations_create:

Create an organization
----------------------

1. Click **Create organization**.

2. Fill in the form:

   - **Name** (required).
   - **Description**.
   - **Instance groups**: the instance groups this organization runs jobs on.
   - **Execution environment**: the environment used for jobs in this organization when no execution environment is set on the project, job template or workflow. See :ref:`ug_execution_environments`.

3. Click **Create organization**.

Belfry opens the organization. To change it later, use **Edit organization** in the page header. To remove it, use **Delete organization**. Belfry asks you to confirm before it deletes an organization.

An organization page has these tabs:

- **Details**: name, description, execution environment, instance groups and galaxy credentials. The galaxy credentials are shown here but cannot be edited in the form; set them through the API (the ``galaxy_credentials`` related endpoint of the organization).
- **Users Access**: the users that have roles on the organization.
- **Teams Access**: the teams that have roles on the organization.
- **Execution Environments**: the execution environments that belong to the organization.
- **Notifications**: the notifiers that this organization uses.

.. index::
   pair: organizations; users
   pair: organizations; teams
   pair: organizations; access

Users and teams in an organization
----------------------------------

Every team belongs to exactly one organization. A user becomes a member of an organization when someone gives the user a role on that organization, for example the **Organization Member** role. Adding a user to an organization makes them a member only. Permissions come from the roles you assign. See :ref:`rbac-ug` for the list of roles.

The **Users Access** tab lists every user with a role on the organization, with their roles. The **Teams Access** tab does the same for teams.

To give a user roles on the organization:

1. Open the organization and select the **Users Access** tab.
2. Click **Add roles**. A wizard opens.
3. Select the users, click **Next**, select the roles to apply, click **Next**, review the choice and confirm.

The user must already exist. See :ref:`ug_users_create`. The **Teams Access** tab works the same way for teams. See :ref:`ug_team_create`.

To take a role away, select the row and use **Remove role**, or select several rows and use **Remove roles**. Belfry asks you to confirm.

You can also manage membership from the other side. On the **Users** page, the actions **Add users to organizations** and **Remove users from organizations** change the membership of the selected users.

.. index::
   pair: organizations; notifications

Notifications
-------------

The **Notifications** tab lists the notifiers that exist in Belfry. Use the toggles to choose which of them send a message for this organization, for the events started, success, failure and approvals. If the list is empty, create notifiers first from **Notifiers** under **Administration**. See :ref:`ug_notifications`.
