.. _ug_workflows:

Workflows
=========

.. index::
   single: workflows

A workflow links a sequence of job templates and other steps that may or may not share inventories, playbooks or permissions. It tracks the whole set of jobs, for example of a release process, as a single unit. Like job templates, workflow job templates have roles for *Admin* and *Execute*, and an extra *Approve* role.

The steps of a workflow are called nodes and are linked to each other in a graph. A node can be:

- a job template,
- a workflow job template (a workflow inside a workflow),
- a project sync (an update from source control),
- an inventory source sync,
- a management job,
- an approval, which pauses the workflow until someone approves or denies it, see :ref:`ug_wf_approval_nodes`.

A template can be used in several workflows, or several times in the same workflow. When you launch a workflow, Belfry saves a copy of the graph in the workflow job. As the workflow runs, a job is started for each node from the template that the node points to.

The settings of a job template that have **Prompt on launch** selected (such as job type, limit, tags and credentials) can be set on the node. You are not asked for them at launch. A job template that prompts for its inventory and has none can be used in a workflow: give it an inventory on the node, or set the inventory of the workflow. A job template cannot be used in a node if it has no project, or has no inventory and does not prompt for one.

Workflow scenarios and considerations
-------------------------------------

Consider these points when you build workflows:

- A node that has no parent (a root node) runs when the workflow starts. Its run condition is always and cannot be changed.
- Each link between nodes has a run condition. The child runs **on success** of the parent, **on failure** of the parent, or **always**, whatever the result. A canceled or errored parent counts as a failure. These conditions apply to the nodes, not to the workflow job template. A node can have several parents and several children.
- If a node has several children, they run in parallel (they are siblings).
- A workflow job fails if a job of one of its nodes fails and that failure is not followed by a node that runs **on failure** or **always**.
- If you delete a node, the nodes that were linked to it are connected to its parent, and keep their run condition.
- Several parents can converge on one node. By default, this node runs as soon as all of its parents have finished and at least one of them ended in the way that its link asks for (**Any**). You can change this on the node to **All**, which only runs the node if every parent ended in the way its link asks for. See :ref:`convergence rules <convergence_node>`.
- A workflow can contain other workflows. If this would create a loop (a workflow that runs itself), Belfry marks the inner workflow as failed with a message that it found a recursion.
- A node whose template was deleted counts as failed, and its failure links are followed. This can happen if a template is deleted, or when you copy a workflow and cannot use the template of a node.
- You can launch several workflows at the same time (when **Enable concurrent jobs** is selected on the template), schedule them, and set notifiers on them, like for job templates.
- The inventory, limit and source control branch of a workflow, if set or prompted for, are passed to the nodes whose template prompts for them. If a workflow and a node both give a value for the same field, the value of the workflow wins. Templates that do not prompt for an inventory use their own inventory and ignore the one of the workflow.
- If the workflow prompts for an inventory, schedules and other callers of the workflow can provide it.
- If you slice a job template (see :ref:`ug_job_slice`), Belfry creates a workflow job for it.

Extra variables
---------------

.. index::
   pair: workflows; survey extra variables
   pair: surveys; extra variables

Like job templates, workflow job templates can have a survey, and variables of their own (**Extra variables**). The answers are combined with the extra variables of the workflow job template and stored in the extra variables of the workflow job. The extra variables of the workflow job are passed to every job template that is started by a node, whether or not it prompts for variables. They override the variables of the job template (see :ref:`ug_jobtemplates_extravars`).

For a workflow that is a node of another workflow, extra variables are only taken over if the inner workflow prompts for them or has a survey.

In addition, a job can use the artifacts of the jobs that ran before it in the same branch of the workflow. Artifacts are set by the ``set_stats`` module of Ansible. Artifacts of grandparent nodes are included, and the artifacts of a closer node override the ones of a farther node. The extra variables of the workflow override the artifacts. Artifacts of a workflow that runs inside another workflow are passed on to the next nodes.

For example, two playbooks in a workflow can share the URL of a test result:

- ``invoke_set_stats.yml``, the first playbook:

  .. code-block:: yaml

     ---
     - hosts: localhost
       tasks:
         - name: Upload the test results
           ansible.builtin.shell: 'curl -F "file=@integration_results.txt" https://files.example.com/upload'
           register: result

         - name: Artifact the URL of the results for the next jobs
           ansible.builtin.set_stats:
             data:
               integration_results_url: "{{ (result.stdout | from_json).link }}"

- ``use_set_stats.yml``, the second playbook, which runs after the first:

  .. code-block:: yaml

     ---
     - hosts: localhost
       tasks:
         - name: Get the test results
           ansible.builtin.uri:
             url: "{{ integration_results_url }}"
             return_content: true
           register: results

         - name: Output the test results
           ansible.builtin.debug:
             msg: "{{ results.content }}"

The first playbook stores the URL in the artifact ``integration_results_url``. Belfry passes it to the next job as the extra variable ``integration_results_url``, which the second playbook uses.

.. note::

   Artifacts only work with the default of ``per_host: false`` for ``set_stats``. When several parents converge on one node, the artifacts of the parents are merged in an undefined order. Use unique keys.

Workflow states
---------------

A workflow job has the same statuses as other jobs: **Pending**, **Waiting**, **Running**, **Successful**, **Failed**, **Error** and **Canceled**. If you cancel a job that is part of a workflow, only its branch is canceled. If you cancel the workflow job, the whole workflow is canceled.

Role-based access control
-------------------------

To create a workflow job template, you need to be a system administrator, an organization administrator, or have the *Organization WorkflowJobTemplate Admin* role in the organization of the template. To edit or delete one, you need the *Admin* role on it. To add a template to a workflow job template, you need *Execute* access to that template (and *Use* access to an inventory you set on the node).

You can run a workflow that contains templates you have no access to, if you have the *Execute* role on the workflow. Users with the *Approve* role on the workflow (or on its organization) can approve its approval nodes, see :ref:`ug_wf_approval_nodes`. For all roles, see :ref:`rbac-ug`.

To copy or relaunch a workflow, you should have access to all resources of its nodes. When you copy a workflow and cannot use a template, inventory or credential of a node, that field of the node is empty in the copy.
