.. _ug_projects:

Projects
========

.. index::
   single: projects

A project is a logical collection of Ansible playbooks.

You can manage playbooks and playbook directories by placing them manually under the project base path on your Belfry server, or by keeping them in a source control system. Belfry supports Git, Subversion and remote archives.

.. note::

    By default, the project base path is ``/var/lib/awx/projects``. An administrator can change it with the ``PROJECTS_ROOT`` setting.

The **Projects** page (under **Projects** in the navigation) lists the projects that are available. Use the filters above the list to find a project by name, source control type or status.

For each project you can sync it (**Sync project**), run one of its playbooks directly (**Run playbook**), edit it (**Edit project**), copy it (**Copy project**) or delete it (**Delete project**). Projects can be updated while a related job is running. For a big project (around 10 GB), disk space on ``/tmp`` may be an issue.

The status of a project is one of the following:

-  **Pending**: The source control update has been created, but is not queued or started yet. Like every job, it stays pending until its dependencies are done and there is enough capacity to run it.
-  **Waiting**: The source control update is in the queue and waits to be executed.
-  **Running**: The source control update is in progress.
-  **Successful**: The last source control update succeeded.
-  **Failed**: The last source control update failed.
-  **Error**: The last source control update failed to run at all.
-  **Canceled**: The last source control update was canceled.
-  **Never updated**: The project uses source control, but has never been updated.
-  **OK**: The project does not use source control and is correctly in place.
-  **Missing**: The project directory is absent from the project base path.

.. note::

  A project with source control type Manual cannot be updated from source control. To use source control actions, change its source control type.

.. _ug_projects_add:

Add a new project
-----------------

.. index::
   pair: projects; add new

To create a new project:

1. On the **Projects** page, click **Create project**.

2. Fill in the following fields:

   -  **Name** (required).
   -  **Description** (optional).
   -  **Organization** (required): The organization the project belongs to.
   -  **Execution environment** (optional): The execution environment that runs jobs of this project by default. You can only choose one after you selected an organization.
   -  **Source control type** (required): Manual, Git, Subversion or Remote Archive. The fields below depend on this choice. See :ref:`ug_manual` and :ref:`ug_projects_scm_types`.

3. Click **Create project**.

.. _ug_manual:

Manage playbooks manually
~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: projects; playbooks
   single: playbooks; manage manually

-  Create one or more directories to store playbooks under the project base path (for example, ``/var/lib/awx/projects/``).
-  Create or copy playbook files into the playbook directory.
-  Make sure the playbook directory and files are owned by the same UNIX user and group that Belfry runs as, and that the permissions are appropriate.

For source control type **Manual**, the form shows a read-only **Project base path** and a required **Playbook directory** field. Choose one of the directories found in the base path. Each directory can only be used by one project. If the list is empty, the form shows a warning: either no directories exist in the base path, or all of them are already used by a project. Create the directory and reload the form.

If you cannot see a directory, check the permissions and SELinux context of the project directory and files.

.. _ug_projects_scm_types:

Manage playbooks using source control
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: projects; playbooks
   pair: Git; source control
   pair: SCM; types
   pair: Subversion; source control
   single: playbooks; source control

Git and Subversion
^^^^^^^^^^^^^^^^^^

Choose **Git** or **Subversion** as the **Source control type**. The **Type details** section then asks for:

-  **Source control URL** (required): The URL of the repository. The help text next to the field shows examples.
-  **Source control branch/tag/commit** (Git only): Optional. A branch, tag, commit hash or other ref to check out. Some commit hashes and refs are not available unless you also set a refspec. If empty, the default branch of the repository is used.
-  **Source control refspec** (Git only): Optional, for advanced users. Which extra references to download from the remote. See :ref:`ug_job_branching`.
-  **Revision number** (Subversion only): Optional. The revision to check out.
-  **Source control credential**: Optional. Select a credential of type Source Control if the repository needs authentication.

The **Options** section has these checkboxes:

-  **Clean**: Removes any local modifications before an update.
-  **Delete**: Deletes the local repository completely before an update. For large repositories this can make updates much slower.
-  **Track submodules** (Git only): Submodules track the latest commit on their branch instead of the revision recorded by the main project. This is the same as the ``--remote`` flag of ``git submodule update``.
-  **Update revision on launch**: Updates the project to the current revision of the remote before every job that uses it. It also refreshes the roles and collections cache (see :ref:`ug_galaxy` and :ref:`ug_collections`). When you select it, a **Cache Timeout** field appears: the time in seconds in which a previous project update is still considered current. A job that starts within that time does not trigger a new update. This avoids a pile of updates when jobs start faster than a project can sync.
-  **Allow branch override**: Lets job templates and inventory sources that use this project run with another branch or revision than the project's. See :ref:`ug_job_branching`.

Click **Create project** to save.

Remote archive
^^^^^^^^^^^^^^

.. index::
   pair: remote archive; source control

A remote archive project is built from a versioned artifact, for example a release archive or a build artifact, that contains everything the project needs.

Choose **Remote Archive** as the **Source control type**, then fill in:

-  **Source control URL** (required): The URL of the archive. Belfry downloads it and unpacks it into the project path.
-  **Source control credential**: Optional. Select a credential of type Source Control if the download needs authentication.

The **Options** section offers **Clean**, **Delete**, **Update revision on launch** and **Allow branch override**. Because an archive is meant to be an unchanging artifact, **Update revision on launch** and **Allow branch override** are not recommended. It is also advisable to turn off role download (see :ref:`ug_galaxy`).

Updating projects from source control
-------------------------------------

.. index::
   pair: projects; source control update

Right after you create a project that uses source control, Belfry starts an update that fetches the project from the remote. To update an existing project later, click **Sync project** on the **Projects** page or on the project's page. The status in the list changes while the update runs. Click the status to open the output of the update.

.. _ug_projects_launch_playbook:

Run a playbook directly
-----------------------

.. index::
   pair: projects; run playbook

Belfry can run a playbook of a project without a job template. This is useful for one-off runs.

Click **Run playbook** on the **Projects** page or on the project's page. The button is not shown when an administrator turned this feature off (the ``ALLOW_DIRECT_PLAYBOOK_LAUNCH`` setting, on by default). You need the same access as for creating a job template from the same resources: *use* on the project, the inventory, the credentials and the instance groups, and *read* on the execution environment.

The **Run playbook** form asks for:

-  **Playbook** (required): One of the playbooks found in the project. If the project has exactly one playbook, it is preselected.
-  **Inventory** (required).
-  **Credentials**: Optional. You can select one credential of each type. If a credential asks for a password at launch, a **Credential passwords** section appears and you must enter it.
-  **Limit**: A host pattern to reduce the hosts that the playbook runs on.
-  **Job type**: **Run** (default) or **Check**. Check runs the playbook in check mode and makes no changes.
-  **Verbosity**: 0 (Normal) to 5 (WinRM Debug).
-  **Extra variables**: Optional, in YAML or JSON.

The **Advanced** section (collapsed by default) has:

-  **Source control branch**: Only shown when the project allows branch override. Empty means the project's branch.
-  **Execution environment**, **Instance groups**, **Forks** and **Timeout** (in seconds, 0 for no timeout).
-  **Job tags** and **Skip tags**.
-  **Show changes**: Shows the changes that tasks make, like ``--diff`` in Ansible.
-  **Privilege escalation**.
-  **Enable fact storage**: Stores the facts gathered by the job (see :ref:`ug_fact_caching`).

Click **Run playbook**. Belfry creates a normal job named ``<project> / <playbook>`` and opens its output. The job appears in the jobs list, has events, can be canceled and relaunched, and sends the notifications of the project and its organization. Extra variables given at launch are not used for Jinja templating, like variables prompted from a job template.

To keep a job that you ran this way, open its details and click **Save as job template**. Enter a name (required, unique within the organization of the project) and optionally a description. Belfry creates a job template with the project, playbook, inventory, credentials and settings of the job and opens it. You can then, for example, schedule it. Saving needs the same access as creating a job template by hand. Jobs that were launched from a job template do not offer this action.

For the API, see :ref:`api_launch_playbook`.

Work with permissions
---------------------

.. index::
   pair: projects; permissions

Roles control who can read, change and use a project. Open a project and use the **User Access** and **Team Access** tabs to see who has a role on it and to give roles to users and teams. See :ref:`rbac-ug` for the roles that exist.

Work with notifications
-----------------------

The **Notifications** tab of a project (only shown to users who can manage notifiers) lists the notifiers that exist. Use the toggles to turn the notifiers on or off for events of this project. For more detail, see :ref:`ug_notifications_on_off`, and :ref:`ug_notifications_types` for the available notifier types.

Work with job templates
-----------------------

The **Job Templates** tab of a project lists the job templates that use the project. You can search and sort the list and open a template from it.

Work with schedules
-------------------

.. index::
   pair: projects; scheduling

The **Schedules** tab of a project lists the schedules that update the project. You can review, edit and turn them on or off there. To create a schedule, see :ref:`ug_scheduling`.

.. _ug_galaxy:

Ansible Galaxy support
----------------------

.. index::
   single: Ansible Galaxy
   single: Galaxy support

At the end of a project update, Belfry looks for a file ``roles/requirements.yml`` in the top-level directory of the project. If it exists, Belfry runs:

.. code-block:: none

    ansible-galaxy role install -r roles/requirements.yml -p <project-specific cache location>/requirements_roles -vvv

This file lets you use roles from Galaxy or from other repositories together with your own project, without git submodules. Projects, roles and collections are copied into a private job directory, which is created in ``/tmp`` by default. An administrator can use another location with the **Job execution path** setting (Settings, **Job**). The roles are cached in a subdirectory of the global projects folder and copied from there to the job directory.

By default, roles are downloaded dynamically. An administrator can turn this off with the **Enable Role Download** setting (Settings, **Job**).

Roles are cached, so a change in an upstream role only reaches your jobs after a project update. For example, if your project points to a *playbooks* repository, and its ``roles/requirements.yml`` references a *provision-role* repository, a new commit in *provision-role* does not need a new commit in *playbooks*. It does need a project update. Select **Update revision on launch** in the project options to have the roles downloaded again before every job run.

For the syntax of ``requirements.yml``, see the `role requirements section`_ of the Ansible documentation.

.. _role requirements section: https://docs.ansible.com/ansible/latest/galaxy/user_guide.html#installing-multiple-roles-from-a-file

Jobs run in an isolated environment. If directories on the Belfry host must be visible to jobs, list them in the **Paths to expose to isolated jobs** setting (Settings, **Job**), or set ``AWX_ISOLATION_SHOW_PATHS`` in the settings file, for example ``AWX_ISOLATION_SHOW_PATHS = ['/list/of/', '/paths']``.

.. _ug_collections:

Collections support
-------------------

.. index::
   single: Ansible collections
   single: collections support

Belfry supports project-specific `Ansible collections <https://docs.ansible.com/ansible/latest/collections_guide/index.html>`_ in job runs. If your project has a file ``collections/requirements.yml``, Belfry installs the collections listed in it during the project update that runs before a job.

By default, collections are downloaded dynamically. An administrator can turn this off with the **Enable Collection(s) Download** setting (Settings, **Job**).

Like roles, collections are cached. Select **Update revision on launch** in the project options to make sure they are downloaded again before each job run.

.. _ug_collections_usage:

Using collections from a Galaxy server
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To download collections from a Galaxy server that needs authentication, create a credential of type **Ansible Galaxy/Automation Hub API Token** with these fields:

-  **Galaxy Server URL**: The URL of the Galaxy server (or of the repository on it).
-  **Auth Server URL**: Only when the server uses token authentication through a Keycloak server (the token endpoint URL).
-  **API Token**: The token for the server.

Then add the credential to the organization of the project. Organization Galaxy credentials are managed through the API (``/api/v2/organizations/<id>/galaxy_credentials/``). You can add several credentials, and each organization can use different servers. Belfry tries them in order.

If the server uses a self-signed certificate, an administrator can turn on the **Ignore Ansible Galaxy SSL Certificate Verification** setting (Settings, **Job**). This setting applies to all projects.

Finally, make sure the project contains ``collections/requirements.yml`` and sync the project. Belfry fetches the collections and installs them for every job template that uses the project.

.. note::

  If updates are needed from Galaxy or collections, a sync downloads the required roles and collections, which uses space in ``/tmp``. For a big project (around 10 GB), disk space on ``/tmp`` may be an issue.

For more information on collections, see the `Ansible documentation on using collections <https://docs.ansible.com/ansible/latest/user_guide/collections_using.html>`_.
