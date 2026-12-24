.. _ug_JobTemplates:

Job templates
=============

.. index::
   single: job templates
   pair: job types; run
   pair: job types; check

A job template is a definition and set of parameters for running an Ansible job. Job templates are useful to run the same job many times. They also encourage reuse of playbook content and collaboration between teams.

Open **Templates** in the navigation to see the job templates and workflow job templates you can see. The list has a **Type** column that tells them apart (see :ref:`ug_wf_templates` for workflow job templates). You can sort and filter the list, see :ref:`ug_search`. A warning next to a name (with the tooltip *Resources are missing from this template.*) means that the template has no project, or no inventory while it does not prompt for one at launch. Such a template cannot be launched.

Each row has actions to launch, edit, copy and delete the template. To delete several templates at once, select them and use the delete action of the toolbar. Before you delete a job template, check that no workflow job template uses it.

.. note::

   Many fields of a job template have a **Prompt on launch** checkbox. If it is selected, Belfry asks for a value for that field each time the template is launched. The value of the template is then only the default. When you use the template as a node of a workflow, the workflow node can set these values too. See :ref:`ug_wf_editor`.

Create a job template
---------------------

To create a job template:

1. Open **Templates**, click **Create template** and choose **Create job template**.

2. Fill in the form. The table lists the fields in the order of the form.

.. list-table::
   :widths: 15 65 20
   :header-rows: 1

   * - Field
     - Description
     - Prompt on launch
   * - **Name**
     - A name for the job template (required).
     - No
   * - **Description**
     - Optional description.
     - No
   * - **Job type**
     - **Run** runs the playbook and makes the changes. **Check** is a dry run: Ansible reports the changes it would make, but makes none. Tasks that do not support check mode are skipped. Required unless you prompt for it.
     - Yes
   * - **Inventory**
     - The inventory to run against. You can only select an inventory you may use. Required unless you prompt for it. If you prompt for it, the template can be saved without an inventory.
     - Yes
   * - **Project**
     - The project that holds the playbook (required).
     - No
   * - **Playbook**
     - The playbook to run (required). The list shows the playbooks that Belfry found in the selected project, so select a project first.
     - No
   * - **Source control branch**
     - Only shown when the selected project allows branch override. Branch, tag or commit to use for the run. If empty, the project's setting is used. See :ref:`ug_job_branching`.
     - Yes
   * - **Execution environment**
     - The container image to run the job in. The list is filtered by the organization of the template. If you leave it empty, a default execution environment is used. See :ref:`ug_execution_environments`.
     - Yes
   * - **Credentials**
     - The credentials the job uses. You can select one credential of each type. Only credential types that apply to jobs are listed (for example machine, network, vault, Kubernetes and custom credentials). If you prompt for credentials and select none, you must select a machine credential at launch. If you select credentials and prompt, the selected ones are the defaults, and a credential you choose at launch replaces the default of the same type.
     - Yes
   * - **Labels**
     - Optional labels such as ``dev`` or ``test`` to group and filter templates and jobs. A label is created when you first add it and belongs to the organization of the template. Jobs get the labels of the template at the time of launch.
     - Yes
   * - **Forks**
     - The number of parallel processes Ansible uses. Empty or less than 1 uses the Ansible default, which is usually 5 and can be changed in ``ansible.cfg``.
     - Yes
   * - **Limit**
     - A host pattern that narrows the hosts of the inventory. Separate several patterns with colons. As in Ansible, ``a:b`` means group a or b, ``a:b:&c`` means a or b, but also in c, and ``a:!b`` means a but not b.
     - Yes
   * - **Verbosity**
     - How much output Ansible produces: 0 (Normal), 1 (Verbose), 2 (More Verbose), 3 (Debug), 4 (Connection Debug) or 5 (WinRM Debug). Higher levels produce a lot of output. Use 4 and 5 only for troubleshooting.
     - Yes
   * - **Job slicing**
     - The number of slices to split the job into. Each slice runs the same tasks on a part of the inventory. See :ref:`ug_job_slice`.
     - Yes
   * - **Timeout**
     - The number of seconds after which a running job is canceled. A positive value is used as is. 0 uses the global **Default job timeout** from the Jobs settings, which is no timeout unless an administrator changed it. A negative value means no timeout for this template, whatever the global setting.
     - Yes
   * - **Show changes**
     - Shows the changes made by tasks, where the module supports it. This is the same as ``--diff`` in Ansible.
     - Yes
   * - **Instance groups**
     - The instance groups the job may run on, in order of preference. If the first group has no capacity, the next one is tried. A group you prompt for replaces the groups of the inventory and the organization. You need access to an instance group to use it. See :ref:`ug_instance_groups`.
     - Yes
   * - **Job tags**
     - Run only the parts of the playbook that have these tags. Type a tag and choose the **Create** entry to add it.
     - Yes
   * - **Skip tags**
     - Skip the parts of the playbook that have these tags.
     - Yes
   * - **Extra variables**
     - Variables passed to the playbook, like ``-e`` of ``ansible-playbook``. Use YAML or JSON. See :ref:`ug_jobtemplates_extravars`.
     - Yes

3. Select the options you need:

   - **Privilege escalation**: Runs the playbook with privilege escalation. This is the same as ``--become`` for ``ansible-playbook``.
   - **Provisioning callback**: Lets a host call Belfry over the REST API and start this job template for itself. See :ref:`ug_provisioning_callbacks`.
   - **Enable webhook**: Lets a source control service start this job template. See below.
   - **Concurrent jobs**: Allows several jobs of this template to run at the same time. See :ref:`ug_job_concurrency`.
   - **Enable fact storage**: Stores the Ansible facts that the job gathers for the hosts of the inventory. See :ref:`ug_fact_caching`.
   - **Prevent instance group fallback**: If selected, the job only uses the instance groups of the template. The instance groups of the inventory and the organization are not added.

.. _ug_jt_enable_webhooks:

If you select **Enable webhook**, the form shows more fields:

   - **Webhook service**: The service that sends the webhooks: **GitHub**, **GitLab** or **Bitbucket Data Center**.
   - **Webhook URL**: The URL the service posts to. It is filled in after you save the template.
   - **Webhook key**: A shared secret that the service uses to sign its payloads. Set it in the settings of the webhook on the service. The key is created when you save the template. The button next to it creates a new key.
   - **Webhook credential**: An optional credential with a personal access token, which Belfry uses to report the status of the job back to the service. Only credentials of the matching token type are offered. Belfry does not include the GitHub and GitLab token credential types by default, so this field is empty unless such a credential type exists.

For more information about webhooks, see :ref:`ug_webhooks`.

4. Click **Create job template** (when editing, **Save job template**).

After saving, Belfry shows the details of the template. Use the **Launch template** and **Edit template** actions there. The template has these tabs:

   - **Details**
   - **Team Access** and **User Access**: Who has a role on the template. The job template roles are *Admin*, *Execute* and *Read*. See :ref:`rbac-ug`.
   - **Schedules**: See :ref:`ug_scheduling`.
   - **Jobs**: The jobs that ran from this template. Jobs of a sliced template show up as workflow jobs.
   - **Survey**: See below.
   - **Notifications**: Only shown to users who can manage notifiers. Use the toggles to turn notifiers on or off for events of this template. See :ref:`ug_notifications_on_off`.

.. _ug_surveys:

Surveys
-------

.. index::
   pair: job templates; surveys

A survey asks the person who launches the template a set of questions. The answers become extra variables of the job. Surveys also validate the input. Use them, for example, to give developers a "push to stage" button that asks "Which tag should we release?" without requiring any Ansible knowledge.

Surveys also work for workflow job templates, see :ref:`ug_wf_surveys`.

.. _ug_surveys_create:

Create a survey
~~~~~~~~~~~~~~~

.. index::
   single: surveys; creation

1. Open the template and click the **Survey** tab.

2. Click **Create survey question**.

3. Fill in the question:

   - **Question**: The question to ask (required).
   - **Description**: Optional help text for the person who answers.
   - **Answer variable name**: The name of the variable that stores the answer (required). The playbook uses this name. It cannot contain spaces. Lowercase with underscores, such as ``release_tag``, is recommended.
   - **Answer type**: One of the types below.
   - **Required**: Whether an answer is required. This is selected by default.

   The answer types are:

   - **Text**: A single line of text. You can set a minimum and maximum length and a default answer.
   - **Textarea**: A multi-line text field. You can set a minimum and maximum length and a default answer.
   - **Password**: Like text, but the answer is treated as a secret. It is hidden and is stored encrypted. You can set a minimum and maximum length and a default answer.
   - **Multiple Choice (single select)**: A list of options of which one can be selected. Enter the options under **Multiple Choice Options** and mark the default option. At least one option is required.
   - **Multiple Choice (multiple select)**: A list of options of which any number can be selected. Options and defaults are entered like above.
   - **Integer**: A whole number. You can set a minimum, a maximum and a default answer.
   - **Float**: A decimal number. You can set a minimum, a maximum and a default answer.

4. Click **Create survey question**.

The question appears in the survey list with its type and default answer. Use the question's actions to edit or delete it. To delete several questions, select them and use **Delete survey questions**. If you have more than one question, use **Manage question order** and drag the questions into the order you want.

The toggle at the top of the list (**Survey enabled** or **Survey disabled**) turns the survey on or off. A template only asks the questions when the survey is enabled.

Optional survey questions
~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   single: surveys; optional questions

Questions that are not **Required** can be left empty. Belfry then passes the variable to the playbook like this:

- If a question of a type other than text or textarea is not answered, no variable is passed.
- If a text or textarea question is not answered and its minimum length is more than 0, no variable is passed.
- If a text or textarea question is not answered and its minimum length is 0, the variable is passed with an empty string as value.

Launch a job template
---------------------

.. index::
   pair: job templates; launching

A job template stores everything you would pass to ``ansible-playbook`` on the command line: the playbook, inventory, credentials, extra variables and all options. Launching it runs the playbook in the same way each time.

You can launch a template with the launch action in the **Templates** list, or with **Launch template** on the details page of the template.

If the template needs more information, Belfry opens the **Prompt on Launch** wizard. It has these steps, and only shows the ones that apply:

- **Prompts**: The fields that have **Prompt on launch** selected. If a credential of the template needs a replacement of the same type, Belfry tells you which type is missing.
- **Credential Passwords**: Passwords or passphrases of credentials that are set to ask at launch.
- **Survey**: The questions of the survey.
- **Review**: A summary of everything that will be used.

.. note::

   When you go back to an earlier step and change a value, the later steps may reset. Fill in the steps in order.

After the launch, Belfry opens the output of the job. If the template slices the job, it opens the workflow job that runs the slices, see :ref:`ug_job_slice`.

Belfry adds the following variables to the extra variables of every job. They are set by the system and cannot be overridden:

- ``awx_job_id``: The ID of the job.
- ``awx_job_launch_type``: How the job started: ``manual``, ``relaunch``, ``callback``, ``scheduled``, ``dependency``, ``workflow``, ``webhook``, ``sync`` or ``scm``.
- ``awx_job_template_id`` and ``awx_job_template_name``: The job template of the job, if it has one.
- ``awx_execution_node``: The execution node that runs the job.
- ``awx_project_revision``: The revision of the source tree that the job uses (the same as ``scm_revision`` of the job).
- ``awx_project_scm_branch``: The branch that is set on the project.
- ``awx_job_scm_branch``: The branch that the job uses, if it overrides the branch of the project.
- ``awx_user_id``, ``awx_user_name``, ``awx_user_email``, ``awx_user_first_name`` and ``awx_user_last_name``: The user that started the job. Not set for jobs from a callback or a schedule.
- ``awx_schedule_id`` and ``awx_schedule_name``: The schedule that started the job, if any.
- ``awx_workflow_job_id``, ``awx_workflow_job_name`` and ``awx_workflow_job_launch_type``: The workflow job that started this job, if any. If that workflow job was started by a schedule, ``awx_parent_job_schedule_id`` and ``awx_parent_job_schedule_name`` are set too.
- ``awx_inventory_id`` and ``awx_inventory_name``: The inventory of the job, if any.

By default every variable is also provided with a ``tower_`` prefix, for example ``tower_job_id``, for compatibility with older playbooks. The ``awx_`` prefix is deprecated. The setting **Include Deprecated AWX Variable Prefix** in the Jobs settings turns it off, so that only the ``tower_`` names are added.

.. _ug_JobTemplates_bulk_api:

.. note::

   You can launch many jobs at once with the ``/api/v2/bulk/job_launch/`` endpoint. It accepts a list of templates, and either all jobs are launched or an error tells why not. The user needs permission to launch all of them. The number of jobs is limited by the setting ``BULK_JOB_MAX_LAUNCH`` (100 by default). Use an ``OPTIONS`` request on the endpoint to see the accepted fields.

Run a playbook without a job template
-------------------------------------

You can also run a playbook of a project directly, without creating a job template first. Use **Run playbook** on a project, see :ref:`ug_projects_launch_playbook`. The job of such a run has a **Save as job template** action on its details page, which turns it into a job template (see :ref:`ug_jobs`). For the API, see :ref:`api_launch_playbook`.

Copy a job template
-------------------

Copying a job template does **not** copy its schedules, notifiers or permissions. You need to set them up again for the copy. The user who copies the template gets the *Admin* role on the copy.

1. Open **Templates**.

2. Use the copy action of the template. The copy has the name of the original, followed by ``@`` and a timestamp.

3. Open the copy, click **Edit template**, change the name and other fields, and save.

.. _ug_fact_caching:

Fact caching
------------

.. index::
   pair: fact caching; playbook

Belfry can store and retrieve Ansible facts for each host through an Ansible fact cache plugin. This is configured for each job template with **Enable fact storage**, and is off by default.

When a job runs with fact storage enabled, Belfry makes the stored facts of all hosts of the inventory available to the job. So you can use ``--limit`` and still have the facts of the whole inventory. When the job finishes, Belfry saves the facts it gathered for the hosts. Facts that are newer than the stored ones replace them. The fact cache plugin of Belfry is only active for jobs with fact storage enabled.

New and changed facts are also sent to the logging system as ``system_tracking`` records with the fields ``host_name``, ``inventory_id`` and ``ansible_facts``.

An administrator can set a maximum age for stored facts with **Per-Host Ansible Fact Cache Timeout** in the Jobs settings. Facts older than that are not made available to jobs. The default of 0 means no timeout.

.. note::

   If the name of a host contains a forward slash (``/``), the facts of that host are not cached. The other hosts of the inventory are not affected.

Fact caching saves a lot of time on large inventories. Gathering facts for a thousand hosts can take minutes, while the cached facts are read from the database. Do not set up fact caching in ``ansible.cfg``, because that can conflict with the plugin of Belfry.

To clear the facts of the hosts a job runs on, run a playbook with the Ansible ``clear_facts`` meta task:

.. code-block:: yaml

   - hosts: all
     gather_facts: false
     tasks:
       - name: Clear gathered facts from all currently targeted hosts
         meta: clear_facts

The stored facts of a host are available at ``/api/v2/hosts/<id>/ansible_facts/``. You can search hosts by their facts, see :ref:`api_fact_search`, and get all information about a host in one request, see :ref:`api_host_overview`. The web UI can also filter hosts by facts, see :ref:`ug_host_filter_facts`.

.. _ug_provisioning_callbacks:

Provisioning callbacks
----------------------

.. index::
   pair: job templates; provisioning callbacks

A provisioning callback lets a host start a job template that runs only against itself, instead of waiting for a user to launch a job. It is meant for hosts that configure themselves after they are created, for example after an auto-scaling event or an operating system installation. Typically, a first-boot script or a cron job makes the request. It does not start jobs on other hosts.

To enable callbacks, select **Provisioning callback** in the job template. The form then shows:

- **Provisioning callback URL**: The URL to send the request to, shown once the template is saved. It looks like ``https://<server>/api/v2/job_templates/7/callback/``, where 7 is the ID of the job template.
- **Host config key** (required): A secret that the host must send, so that other hosts cannot request a configuration. The same key can be used by many hosts. Change it at any time to stop hosts from calling back.

The host sends a ``POST`` request with the key as JSON:

.. code-block:: bash

   curl -f -i -H 'Content-Type:application/json' -XPOST \
        -d '{"host_config_key": "my-secret-key"}' \
        https://belfry.example.com/api/v2/job_templates/7/callback/

How Belfry handles the request:

- It looks for the calling host in the inventory of the template, by the address and name of the caller. If it does not find exactly one host, the request is denied. Before it gives up, it runs the inventory sources that have **Update on launch** selected and looks again.
- The job runs with the name of the matching host as limit. The job has launch type ``callback``.
- If a job of this template is already waiting or running for that host, the request is denied, so requests do not pile up.
- The job template must be able to start without user input. If it prompts for values that have no default, or has a required survey question without a default, the request is denied.

A ``GET`` request to the same URL shows the hosts that match the caller, which is useful for testing.

If you use callbacks with a dynamic inventory, select **Update on launch** for the inventory source and set a cache timeout on the source, so that the cloud API is not called for every request.

Passing extra variables to a callback
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: provisioning callbacks; extra variables

You can pass ``extra_vars`` in the JSON body of the request. They are only used when the job template has **Prompt on launch** selected for **Extra variables**:

.. code-block:: bash

   curl -f -H 'Content-Type: application/json' -XPOST \
        -d '{"host_config_key": "my-secret-key", "extra_vars": {"foo": "bar"}}' \
        https://belfry.example.com/api/v2/job_templates/7/callback/

.. _ug_jobtemplates_extravars:

Extra variables
---------------

.. index::
   pair: job templates; extra variables
   single: variable precedence

.. note::

   ``extra_vars`` passed to the launch API are only used if they match a variable of an enabled survey, or if **Prompt on launch** is selected for **Extra variables** on the template. Otherwise they are ignored.

Survey answers are passed as extra variables. Extra variables have a high precedence in Ansible. They override variables of the inventory, the project and the playbook. For example, if the inventory defines ``debug: true``, a survey question with the variable name ``debug`` can override it. To protect a variable, do not use its name in a survey.

Belfry builds the extra variables of a job in this order, where later ones override earlier ones:

1. The extra variables of the job template.
2. The default answers of the survey questions.
3. The values given at launch (prompted extra variables and survey answers).

For a job that runs in a workflow, the extra variables of the workflow and the artifacts of earlier jobs are applied as well, see :ref:`ug_workflows`.

Only the extra variables that are entered in the job template itself can contain Jinja templates. Variables given at launch, including survey answers, are not used for Jinja templating, so ``{{ }}`` stays a plain string. The setting **When can extra variables contain Jinja templates?** (``ALLOW_JINJA_IN_EXTRA_VARS``) in the Jobs settings controls this. Its default is **Only On Job Template Definitions**.

The same variables as YAML and JSON:

.. code-block:: yaml

   launch_to_orbit: true
   satellites:
     - sputnik
     - explorer
     - satcom

.. code-block:: json

   {
     "launch_to_orbit": true,
     "satellites": ["sputnik", "explorer", "satcom"]
   }

Relaunching jobs
~~~~~~~~~~~~~~~~

.. index::
   pair: job templates; relaunch

A relaunch of a job has launch type ``relaunch``. A relaunch does not take the current extra variables of the template. It uses the extra variables that were calculated for the job that is relaunched.

For example, you launch a template without extra variables, which creates job **j1**. You then add ``{"hello": "world"}`` to the template. Relaunching **j1** creates **j2**, which has no extra variables, because **j1** had none. A new launch of the template creates **j3** with the extra variables. Relaunching **j3** creates **j4**, which has them too.

For the relaunch actions, see :ref:`ug_jobs`.
