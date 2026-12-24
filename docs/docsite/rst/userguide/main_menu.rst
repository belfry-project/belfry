.. _ug_ui_main:

The user interface
==================

.. index::
   pair: main menu; overview

The navigation menu on the left gives access to all resources of Belfry.
A bar at the top of every page holds the buttons for the page, the help menu and the user menu.
What you see depends on your user type and your roles: entries for areas you may not use are hidden or empty.

Navigation menu
---------------

.. index::
   single: navigation menu

**Overview**
   The start page. It shows resource counts, job activity, and recently finished jobs and recently updated projects and inventories.
   See :doc:`overview`.

**Jobs**
   All jobs that ran: playbook runs, project updates, inventory updates, ad hoc commands, management jobs and workflow jobs.
   See :ref:`ug_jobs`.

**Templates**
   Job templates and workflow job templates. Create them from **Create template**.
   See :ref:`ug_JobTemplates` and :ref:`ug_workflows`.

**Schedules**
   All schedules of templates, projects, inventory sources and management jobs.
   See :doc:`scheduling`.

**Projects**
   Collections of playbooks. See :ref:`ug_projects`.
   From a project you can sync it, or run one of its playbooks directly with **Run playbook**.

**Infrastructure**
   - **Topology View**: the connections between the nodes of the cluster. Only superusers see this entry.
   - **Inventories**: inventories, smart inventories and constructed inventories. See :ref:`ug_inventories`.
   - **Hosts**: all hosts of all inventories you can see, with a filter on facts. Each host has an **Overview** tab.
   - **Instance Groups**: see :ref:`ug_instance_groups`.
   - **Instances**: the nodes that run jobs.
   - **Execution Environments**: the container images that jobs run in. See :ref:`ug_execution_environments`.

**Analytics**
   Shown only to superusers and system auditors.

**Administration**
   - **Activity Stream**: a log of changes to resources and who made them.
   - **Workflow Approvals**: approval steps of workflows that wait for a decision. See :ref:`ug_workflows`.
   - **Notifiers**: notification settings, for example email or Slack. See :ref:`ug_notifications`.
   - **Management Jobs**: maintenance jobs, such as cleanup of old jobs, and their schedules.

   **Notifiers** and **Management Jobs** are shown only to superusers.

**Access Management**
   - **Authentication Methods**: the authentication settings.
   - **Organizations**: see :ref:`ug_organizations`.
   - **Teams**: see :ref:`ug_teams`.
   - **Users**: see :ref:`ug_users`.
   - **Roles**: roles and the permissions they grant. See :ref:`rbac-ug`.
   - **Credentials**: see :ref:`ug_credentials`.
   - **Credential Types**: the kinds of credentials. See :ref:`ug_credential_types`.

**Settings**
   - **User Preferences**: display settings that apply only to you. They are stored in your browser.
   - **System**, **Job**, **Logging** and **Troubleshooting**: the settings of the Belfry installation.

   Only superusers can change the installation settings.

Top bar
-------

.. index::
   single: help menu
   single: user menu

From left to right, the top bar has these controls:

- A button that refreshes the data on the page.
- A theme switcher for the colour theme of the interface.
- The notifications list. It shows workflow approvals that wait for a decision and links to each of them.
- The help menu (question mark): **Documentation**, **API explorer** and **About**.
  **API explorer** opens the browsable API at ``/api/v2/docs/``; see :ref:`api_browsable_api`.
  **About** shows the version of Belfry.
- The user menu, labelled with your user name: **User details** opens your user and **Logout** ends your session.

Lists, forms and details
------------------------

Most entries open a list of resources.
Lists have a toolbar with filters and sorting; see :ref:`ug_search`.
Select a name in the list to open the details page of the resource.
The details page has tabs, such as **Details**, **User Access**, **Team Access** and **Jobs**, and actions to edit, copy or delete the resource.
