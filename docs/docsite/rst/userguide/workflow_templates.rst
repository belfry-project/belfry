.. _ug_wf_templates:

Workflow job templates
======================

.. index::
   single: workflow job templates

A workflow job template links a sequence of resources and tracks the full set of jobs, for example of a release process, as a single unit. The resources, called nodes, can be job templates, workflow job templates, project syncs, inventory source syncs, management jobs and approvals. For the concepts, see :ref:`ug_workflows`.

Open **Templates** in the navigation to see job templates and workflow job templates together. The **Type** column tells them apart. You can sort and filter the list, see :ref:`ug_search`. Each row has actions to launch, edit, copy and delete the template. For a workflow job template, the row also has the action **View workflow visualizer**, which opens the graph of the workflow.

Workflow job templates can be used as nodes of other workflow job templates. The settings that have **Prompt on launch** selected can then be set on the node of the outer workflow, and do not change the template itself. See :ref:`ug_wf_editor`.

Create a workflow job template
------------------------------

To create a workflow job template:

1. Open **Templates**, click **Create template** and choose **Create workflow job template**.

2. Fill in the form. Fields that have a **Prompt on launch** checkbox ask for a value at launch when it is selected, and the value of the template is then the default. When the template is used as a node in another workflow, the outer workflow can set the prompted values.

   - **Name** (required) and **Description**.
   - **Organization**: The organization of the template. The list shows the organizations that you can use.
   - **Inventory** (prompt on launch): An optional inventory. Nodes whose template prompts for an inventory use it.
   - **Limit** (prompt on launch): A host pattern that narrows the hosts. Separate patterns with colons, like for job templates.
   - **Source control branch** (prompt on launch): A branch that is applied to all nodes whose template prompts for a branch.
   - **Labels** (prompt on launch): Optional labels to group and filter workflow job templates and jobs. Labels are only added to the workflow, not to the jobs of its nodes.
   - **Job tags** and **Skip tags** (prompt on launch): Tags to run and to skip in the playbooks of the nodes.
   - **Extra variables** (prompt on launch): Variables in YAML or JSON that are passed to all jobs of the workflow, see :ref:`ug_wf_templates_extravars`.

3. Select the options you need:

   - **Enable webhook**: Lets a source control service start the workflow.
   - **Enable concurrent jobs**: Allows several runs of this workflow at the same time, see :ref:`ug_job_concurrency`.

.. _ug_wfjt_enable_webhooks:

If you select **Enable webhook**, the form shows:

   - **Webhook service**: **GitHub**, **GitLab** or **Bitbucket Data Center**.
   - **Webhook URL**: The URL the service posts to. It is filled in after you save.
   - **Webhook key**: A shared secret that the service uses to sign its payloads. It is created when you save. Set it in the settings of the webhook on the service. The button next to it creates a new key.
   - **Webhook credential**: An optional credential with a personal access token that Belfry uses to report the status back to the service. Only credentials of the matching token type are offered. Belfry does not include the GitHub and GitLab token credential types by default.

   For more information, see :ref:`ug_webhooks`.

4. Click **Create workflow job template**.

After you save a new workflow job template, the workflow visualizer opens so that you can build the graph, see :ref:`ug_wf_editor`. If you close the visualizer, you go to the details of the template.

The workflow job template has these tabs:

- **Details**
- **Team Access** and **User Access**: Who has a role on the template. The roles are *Admin*, *Execute*, *Read* and *Approve*, see :ref:`rbac-ug`.
- **Schedules**: See below.
- **Jobs**: The jobs that ran from this template. Open a job to see its graph with the status of each node.
- **Survey**: See below.
- **Notifications**: Only shown to users who can manage notifiers. Use the toggles to turn notifiers on or off for events of this template, including approval events. See :ref:`ug_notifications_on_off`.

Schedules
---------

.. index::
   pair: workflow template; scheduling

The **Schedules** tab lists the schedules of the workflow job template. To create one, see :ref:`ug_scheduling`. If the workflow, or a workflow that it contains, has a survey, or prompts for an inventory, the schedule wizard has a **Prompts** and **Survey** step where you can set these values.

.. _ug_wf_surveys:

Surveys
-------

.. index::
   pair: workflow templates; surveys

Workflow job templates can have a survey, in the same way as job templates. A survey asks questions at launch, and the answers become extra variables of the workflow. Open the **Survey** tab of the template to create, edit, reorder and delete questions, and to turn the survey on or off.

.. _ug_wf_surveys_create:

The question types, the fields of a question and the rules for optional questions are the same as for job templates. See :ref:`ug_surveys` and :ref:`ug_surveys_create`.

.. _ug_wf_editor:

Workflow visualizer
-------------------

.. index::
   pair: workflow templates; workflow visualizer
   pair: visualizer; workflow

The workflow visualizer is where you build the graph of a workflow. Open it with **View workflow visualizer** in the **Templates** list or on the details page of a workflow job template. It also opens after you create a new template. Before you build a workflow, read the considerations in :ref:`ug_workflows`.

The title of the visualizer page shows the name of the template. The toolbar has these items:

- **Save**: Saves your changes to the graph. It is enabled when there are unsaved changes.
- **Add step**: Adds a node.
- A menu with **Documentation**, **Launch workflow** (only when everything is saved and there is at least one step) and **Remove all steps**.
- **Total nodes**: The number of nodes in the graph.
- Buttons to expand the visualizer to the full screen and to collapse it again.

When you close the visualizer with unsaved changes, Belfry asks whether to **Save and exit** or **Exit without saving**.

Build a workflow
~~~~~~~~~~~~~~~~

1. Click **Add step**. In an empty workflow this adds the first node. The **Add step** wizard has these steps:

   - **Node details**
   - **Prompts** (only for templates that prompt on launch)
   - **Survey** (only for templates that have a survey)
   - **Review**

2. On **Node details**, select the **Node type**:

   - **Job Template**
   - **Workflow Job Template**
   - **Approval**: See :ref:`ug_wf_approval_nodes`.
   - **Project Sync**
   - **Inventory Source Sync**
   - **Management Job**: For the cleanup jobs, you also enter the **Days of data to be retained**.

   Then select the template, project, source or management job. Job templates that have no project, or no inventory and no prompt for it, cannot be selected.

3. If the node has a parent, select the **Status**, which is the condition that decides whether the node runs after its parent:

   - **Always run**: Run regardless of the final state of the parent.
   - **Run on success**: Run when the parent succeeded.
   - **Run on fail**: Run when the parent failed.

   A node without a parent always runs when the workflow starts.

.. _convergence_node:

4. Select the **Convergence**. It only matters for a node with more than one parent:

   - **Any** (default): At least one parent must have ended in the way its link asks for. The node waits until all relevant parents have finished.
   - **All**: Every parent must have ended in the way its link asks for. Otherwise the node does not run.

   For a node with no parent, or with only one parent, the setting has no effect.

5. Optionally enter a **Node alias**. If you enter one, the graph shows it on the node in place of the name of the resource.

6. For a job template or workflow job template that prompts on launch, the **Prompts** step lets you set the values for this node, such as inventory, credentials, limit, tags and variables. The **Survey** step asks the questions of the template, if it has a survey. The **Review** step shows what will be used. Required values must be given before you can continue. Credentials that ask for a password at launch cannot be used in a node, because everything must be known when the node is saved.

7. On the last step, confirm the wizard to add the node to the graph.

8. When the graph is complete, click **Save** in the toolbar. Changes to nodes and links are only stored when you save.

Closing the visualizer without saving drops your changes since the last save.

.. _ug_wf_approval_nodes:

Approval nodes
~~~~~~~~~~~~~~

.. index::
   pair: workflow templates; approval nodes

An approval node pauses the workflow until a person approves or denies it. Use it, for example, between playbooks so that someone can check the result before the workflow continues.

For an approval node you enter:

- **Name** (required) and **Description**.
- **Timeout**: Minutes and seconds after which the approval expires. The default is 0, which means it never expires.

The node shows with a clock icon in the graph. When the workflow reaches it, Belfry creates a workflow approval and, if a notifier is turned on for approval events, sends a notification.

Approvals are listed under **Administration**, **Workflow Approvals**. For each one, you can **Approve**, **Deny** or delete it. The status of an approval can be pending (with the time that remains, or *Never expires*), **Approved**, **Denied**, **Timed out**, **Canceled** or **Error**. You can approve or deny an approval if you are a system administrator, or have the *Approve* role on the workflow job template or on its organization (organization administrators and workflow administrators of the organization have it as well). See :ref:`rbac-ug`.

What the workflow does next:

- If the approval is approved, the node counts as successful, and the links **Run on success** and **Run always** are followed.
- If it is denied, or expires, the node counts as failed, and the links **Run on fail** and **Run always** are followed.
- An approval that is already approved, denied or timed out cannot be changed. The API refuses the request.

.. _ug_wf_building_scenarios:

Node building scenarios
~~~~~~~~~~~~~~~~~~~~~~~

Right-click a node to open its menu:

- **Add step**: Only for the start. Adds a root node.
- **Add step and link**: Adds a new node as a child of this node.
- **Edit step**: Opens the node in the wizard, to change its resource, run condition, convergence, alias and prompts.
- **Remove step**: Removes the node. Its children are linked to its parent and keep their run condition.

Click a node to see its details, with the actions to edit or remove it.

To make several children of one node (siblings that run in parallel), use **Add step and link** on the same parent several times. To add another root node that runs at the start, use **Add step** from the start of the graph.

A link is drawn between a parent and its child, with a label that shows the run condition. Right-click a link to open its menu:

- **Run on success**, **Run always** and **Run on fail**: Change the run condition.
- **Remove link**: Removes the link after you confirm. If the node has no other parent, it becomes a root node, which runs when the workflow starts.

To link an existing node to a new parent, drag the connector from the parent node onto the node. A link that would create a loop is not allowed. A new link starts as **Run always**.

Changes to nodes and links, such as a new run condition, are only stored when you save.

.. _legend:

Legend
~~~~~~

The legend of the visualizer explains the symbols:

- **Node types**: Job Template, Workflow Template, Project Sync, Approval Node, Inventory Update and System Job (a management job).
- **Node status types**: Failed and Warning.
- **Run status types**: Run on success, Run on fail and Run always.

Launch a workflow job template
------------------------------

.. index::
   pair: workflow templates; jobs, launching

Launch a workflow job template with the launch action in the **Templates** list, with **Launch template** on its details page, or with **Launch workflow** in the visualizer. If the template prompts for values or has a survey, Belfry asks for them first, like for job templates (see :ref:`ug_JobTemplates`). Belfry then opens the workflow job, which shows the graph and the progress of the nodes.

The jobs of the nodes get the same extra variables as other jobs, see :ref:`ug_JobTemplates`.

Copy a workflow job template
----------------------------

Copying a workflow job template does **not** copy its schedules, notifiers or permissions. You need to set them up again. The user who copies the template gets the *Admin* role on the copy. Use the copy action in the **Templates** list. The copy has the name of the original, followed by ``@`` and a timestamp. Open it and change the name and the other fields.

The nodes and their links are copied. If a node uses a template, inventory or credential that you do not have access to, that field is empty in the copied node.

.. _ug_wf_templates_extravars:

Extra variables
---------------

.. index::
   pair: workflow templates; extra variables

.. note::

   ``extra_vars`` passed to the launch API are only used if they match a variable of an enabled survey, or if **Prompt on launch** is selected for **Extra variables** on the workflow job template.

Survey answers are passed as extra variables. Extra variables have a high precedence, so they can override variables of the inventory and the project. For example, a survey question with the variable name ``debug`` overrides ``debug: true`` of an inventory. To protect a variable, do not use its name in a survey or in the extra variables of the workflow.

The extra variables of a workflow job are the extra variables of the template combined with the survey answers and the values given at launch. They are passed to every job of the workflow, and override the extra variables of the job templates. They in turn override artifacts of earlier jobs. See :ref:`ug_workflows` and :ref:`ug_jobtemplates_extravars`.
