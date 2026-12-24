.. _ug_users:

Users
=====

.. index::
   single: users

A :term:`User` is someone who can sign in to Belfry. What a user can see and do depends on the user type and on the roles the user has, directly or through teams. Users sign in with a username and password.

To open the Users list, click **Users** under **Access Management** in the navigation. You can filter and sort the list. Open a user by clicking the username.

.. _ug_users_create:

Create a user
-------------

1. Click **Create user**.

2. Fill in the form. Fields marked as required must be filled in.

   - **Username** (required): up to 150 characters, only letters, numbers and the characters ``@.+-_``.
   - **User type** (required): see below.
   - **Organization** (required when creating): the organization the user joins.
   - **Password** and **Confirm password** (required when creating).
   - **First name**, **Last name** and **Email**.

3. Click **Create user**.

There are three user types:

- **Normal user**: has read and write access only to the resources for which the user, or one of the user's teams, has a role. This is the default choice for most people.
- **System auditor**: can see every object in Belfry, but cannot run or change anything.
- **System administrator**: also called superuser. Has full read and write access to the whole installation. Assign with care.

.. note::

   The first user that the installation creates (usually ``admin``) is a system administrator. Belfry does not delete the last remaining system administrator. To delete ``admin``, create another system administrator first. You also cannot delete your own account.

Only a system administrator can create or edit users of the types **System administrator** and **System auditor**. Whether organization administrators may create and manage users and teams in their organization depends on the setting **Organization Admins Can Manage Users and Teams** in the **System** settings.

Edit a user
-----------

Use **Edit user** in the page header or the row action. The form is the same as for creating a user. Leave the password fields empty to keep the current password.

The **Details** tab shows the first and last name, email, username, organizations, last login, authentication type, user type and the creation date.

.. _ug_users_delete:

Delete a user
-------------

Use **Delete user** in the page header or the row menu. To delete several users at once, select them in the list and click **Delete users**. Belfry asks you to confirm. The user's name and email are removed.

Organizations, teams and roles of a user
----------------------------------------

A user page has the tabs **Details**, **Organizations**, **Teams** and **Roles**.

.. index::
   pair: users; organizations

**Organizations** lists the organizations the user is a member of. See :ref:`ug_organizations`.

.. index::
   pair: users; teams

**Teams** lists the teams the user is a member of. See :ref:`ug_teams`.

To change membership, use the actions on the Users list. For one user, open the row menu and choose **Add user to teams**, **Remove user from teams**, **Add user to organizations** or **Remove user from organizations**. For several users, select them and use **Add users to teams**, **Remove users from teams**, **Add users to organizations** or **Remove users from organizations**.

.. _ug_users_roles:

Roles of a user
---------------

.. index::
   pair: users; permissions
   pair: users; roles

A role is a set of permissions on a resource, for example "may run this job template". The **Roles** tab lists the roles that are assigned directly to the user. Roles the user gets through team membership appear on the team, not here. The list shows the resource name, the resource type and the role. You can filter it by resource name, resource type and role name.

.. note::

   Being allowed to change a job template does not give access to the inventory, project, credentials or instance groups it uses. Without a role on those, some fields of the job template cannot be edited. Grant the needed roles on each of them.

.. _ug_users_permissions:

Add roles to a user
~~~~~~~~~~~~~~~~~~~

1. On the **Roles** tab of the user, click **Add roles**. A wizard opens.

2. **Select a resource type**, and click **Next**.

3. **Select resources** of that type, and click **Next**.

4. **Select roles to apply**, and click **Next**. The roles on offer depend on the resource type.

5. **Review** the choices and confirm.

The same wizard is available from the **Access** side of a resource, to give roles to several users at once. See :ref:`rbac-ug`.

To remove a role, select the row and use **Remove role**. To remove several, select them and use **Remove roles**. Belfry asks you to confirm.
