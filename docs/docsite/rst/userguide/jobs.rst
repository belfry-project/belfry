.. _ug_jobs:

Jobs
====

.. index::
   single: jobs

A job is one run of a task by Belfry, for example a playbook run against an inventory of hosts. Other kinds of jobs are source control updates of projects, inventory syncs, ad hoc commands, management jobs and workflow jobs.

Open **Jobs** in the navigation to see the jobs and their status. The list shows the name, status, type, start and finish time and more, and you can sort it and search it, see :ref:`ug_search`. A job has one of these statuses:

- **Pending**: The job is created, but not yet started. It waits until it is ready to be run by the system, for example because a dependency (such as a project update) is still running, or because there is not enough capacity in the instance groups it may use.
- **Waiting**: The job is assigned to a node and is about to run.
- **Running**: The job is in progress.
- **Successful**: The job finished without failures.
- **Failed**: The job finished with failures.
- **Error**: The job could not run.
- **Canceled**: The job was canceled before it finished.

The **Type** column tells what kind of job it is: **Playbook run**, **Playbook check**, **Source control update**, **Inventory sync**, **Command** (ad hoc), **Management job** or **Workflow job**. The expanded view of the list also shows who launched the job, the template, inventory, project, execution environment, credentials and labels that it used, and, for jobs of a sliced template, the job slice.

From the list you can open the output of a job (click its name), cancel running jobs, delete finished jobs, and relaunch a job.

.. _ug_job_results:

Job output
----------

.. index::
   single: jobs; results
   single: job results

Click a job to open its page. It has two tabs, **Output** and **Details**. After you launch or relaunch a job, Belfry opens the **Output** tab, which shows what you would see if you ran Ansible on the command line. For a running job, the output updates while the job runs. Use **Follow** to keep the view at the end of the output, and **Unfollow** to stop that.

At the top of the output, a summary shows the number of **Plays**, **Tasks** and **Hosts** of the run, and the number of **Unreachable** and **Failed** hosts, together with the **Elapsed** time.

Search the output
~~~~~~~~~~~~~~~~~

The search of the output has two filters:

- **Search output**: Shows only the lines that contain a keyword.
- **Event**: Shows only the events of the types you select, for example **Host Failed**, **Host Unreachable**, **Host Skipped**, **Host Retry**, **Task Started**, **Play Started**, **Playbook Complete** or **Warning**. You can select as many as you want.

For more about searching, see :ref:`ug_search`.

The buttons next to the output let you expand or collapse all plays and tasks, and scroll to the first, previous, next or last line. In the collapsed view, only the headers of plays and tasks are shown. You can also expand or collapse a single play or task. Things to know about this view:

- Every line that is shown has a line number and a start time.
- A play or task can be collapsed once it is complete.
- If a job has more than 4000 events, Belfry may tell that the output is too large to show. Use the filters to look at the events you need. You can always download the full output (see below).

Host events
~~~~~~~~~~~

.. index::
   single: jobs; host events

Click a line of the output that belongs to a host to open the **Host Details** dialog. It has these tabs:

- **Details**: The **Host**, the **Status**, the **Play**, the **Task**, and, if there is one, the **Module** of the task.
- **Data**: The result of the event in JSON.
- **Output**: The standard output of the task, if it has any.
- **Standard Error**: The standard error output of the task, if it has any.

Host statuses
~~~~~~~~~~~~~

The result of a playbook run is summed up per host at the end of the output:

- **ok**: The tasks ran and returned ok.
- **changed**: A task changed something on the host. Tasks that are idempotent return ok instead of changed when nothing needed to change.
- **failed**: A task failed. Ansible stopped the run for this host.
- **unreachable**: The host could not be reached over the network, or had another fatal error.
- **skipped**: A task was skipped because no change was needed for the host to reach its target state.
- **rescued**: A task failed and its ``rescue`` section ran.
- **ignored**: A task failed and has ``ignore_errors: yes``.

By default Ansible does not show the arguments of tasks in the task header, to avoid leaking sensitive module parameters. This is the Ansible default for ``ANSIBLE_DISPLAY_ARGS_TO_STDOUT`` and Belfry keeps it.

Job details
~~~~~~~~~~~

The **Details** tab shows how the job ran. The fields depend on the type of job. For a playbook run they include:

- **Status**.
- **Job template**: The template the job was launched from. A job from a direct run of a playbook has none.
- **Inventory**, **Project**, **Project update status**, **Revision** (the revision of the source tree that the job used) and **Playbook**.
- **Execution environment**, **Execution node**, **Controller node** and **Instance group** (or **Container group**).
- **Credentials** and **Labels**.
- **Forks**, **Timeout**, **Verbosity**, **Job tags** and **Skip tags**.
- **Launched by**, and the **Schedule**, **Workflow job template** and **Source workflow job** it came from, if any.
- **Job slice**, if the job is one slice of a sliced job.
- **Explanation**: Why the job failed or was canceled, if Belfry knows.
- **Extra variables** that the job used.

The details of a source control update show the project, the revision and the status of the update. The details of an inventory sync show the inventory, the **Source** (the type of the inventory source) and the project that the source uses, if any. Click the names to open the related template, project, inventory or credential.

Workflow jobs
~~~~~~~~~~~~~

The **Output** tab of a workflow job shows the graph of the workflow with the status of each node, instead of text output. Each node shows its status and the elapsed time. The **View workflow visualizer** action in the header opens the workflow job template in the visualizer. See :ref:`ug_workflows`.

Actions on a job
----------------

The actions of a job are in the header of its page and in the rows of the job list.

Relaunch
~~~~~~~~

**Relaunch job** runs the job again. It is available for jobs that you may start, but not for management jobs. A relaunch is not an exact copy: Belfry applies the values that were given at launch to the template again, and values that were not given come from the template as it is now. If a credential asks for a password, Belfry asks for it first.

If a playbook run **failed**, the button is **Relaunch using host parameters**, with two choices:

- **Relaunch on all hosts**: Runs on all hosts that the original job ran on.
- **Relaunch on failed hosts**: Runs only on the hosts that failed.

A relaunch of a job of a sliced template runs the same slice, not the whole sliced job. To run the whole sliced job again, relaunch the workflow job. See :ref:`ug_job_slice`.

Cancel
~~~~~~

**Cancel job** stops a job that is pending, waiting or running. You need permission to start the job. The job gets the status **Canceled**. Canceling a job in a workflow cancels that branch of the workflow. Canceling the workflow job cancels the whole workflow. To cancel several jobs, select them in the list and use **Cancel jobs**.

Download output
~~~~~~~~~~~~~~~

**Download output** saves the output of the job as a file.

Save as job template
~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: jobs; save as job template

A job that ran a playbook directly from a project (see :ref:`ug_projects_launch_playbook`) has no job template. Its page has the action **Save as job template**. Enter a **Name** and an optional **Description**. Belfry creates a job template with the project, playbook, inventory, credentials, instance groups, variables and other settings of the job, and opens it, so you can, for example, schedule it or give others access. The name must be unique in the organization of the project. You need the same access as for creating the job template by hand. The action is not shown for jobs that were launched from a job template. For the API, see :ref:`api_launch_playbook`.

Delete
~~~~~~

**Delete job** removes a job and its output from Belfry. You cannot delete a job that is running, and you need permission to delete it. To delete several jobs, select them and use **Delete jobs**. Administrators can also remove old jobs automatically with a cleanup management job.

.. _ug_job_concurrency:

Capacity and job impact
-----------------------

.. index::
   pair: jobs; capacity
   pair: jobs; forks

Every instance has a capacity, which is based on its memory and CPU and can be adjusted. A job takes a part of the capacity of the instance it runs on. This part is the *impact* of the job. Belfry normally only starts a job when an instance of one of its instance groups has enough capacity left. Otherwise the job stays **Pending**.

The impact of a playbook run is the number of forks plus one. If the job has fewer hosts than forks, the number of hosts is used instead of the forks. A job that has forks set to 0 counts as 5 forks. For a slice of a sliced job, only the hosts of that slice are counted.

Jobs of one template only run at the same time when the template has **Concurrent jobs** selected. Without it, a second job of the same template waits for the first one to finish. Slices of a sliced job always run at the same time as far as capacity allows, see :ref:`ug_job_slice_execution`. A job also waits while a project update or inventory sync that it depends on is running.

For more about instance groups, see :ref:`ug_instance_groups`.

Job branch overriding
---------------------

A job template can run a branch, tag or commit other than the one of its project, if the project allows it. See :ref:`ug_job_branching`.
