.. _ug_job_branching:

Job branch overriding
=====================

A project names the branch, tag or reference to use from source control in its **Source control branch/tag/commit** field.

A project also has the option **Allow branch override**. When it is selected, project administrators can delegate the choice of branch to the job templates that use the project, which only need the *use* role on the project. The same applies to inventory sources that use the project and to running a playbook directly (see :ref:`ug_projects_launch_playbook`).

Source tree copy behavior
~~~~~~~~~~~~~~~~~~~~~~~~~

Every job run has its own private data directory. This directory contains a copy of the project source tree for the ``scm_branch`` the job is running. Jobs can change files in the project folder and use those changes while they run. The folder is temporary and is cleaned up at the end of the job run.

If **Clean** is selected, Belfry discards modified files in its local copy of the repository. It does this with the ``force`` parameter of the Ansible `git`_ or `Subversion`_ modules.

.. _`git`: https://docs.ansible.com/ansible/latest/collections/ansible/builtin/git_module.html#parameters
.. _`Subversion`: https://docs.ansible.com/ansible/latest/collections/ansible/builtin/subversion_module.html#parameters

Project revision behavior
~~~~~~~~~~~~~~~~~~~~~~~~~

During a project update, Belfry stores the revision of the default branch (the branch of the project). Jobs that use the project run with this revision. If a job uses another branch (not a commit hash or tag), Belfry pulls the newest revision from the remote right before the job starts. This revision is shown in the **Source control revision** of the job and of its project update.

As a result, offline job runs are impossible for non-default branches. To be sure that a job runs a fixed version, use tags or commit hashes. Project updates only save the revision of the default branch.

The branch field of a job template is not validated, so the project must be updated to make sure the branch exists. If the branch is set or prompted for, the **Playbook** field of the job template is not validated either. You need to launch the job template to check that the playbook exists.

Git refspec
~~~~~~~~~~~

.. index::
   pair: git refspec; templates

The **Source control refspec** field of a Git project tells Belfry which extra references to download from the remote. Examples:

1. ``refs/*:refs/remotes/origin/*``: fetches all references, including remotes of the remote.
2. ``refs/pull/*:refs/remotes/origin/pull/*`` (GitHub specific): fetches all references of all pull requests.
3. ``refs/pull/62/head:refs/remotes/origin/pull/62/head``: fetches the reference of one GitHub pull request.

For large repositories, think about the performance impact of the first two examples.

The refspec determines which branches you can use as override. For example, with the first or second refspec you can use a pull request as branch (``pull/N/head``), which is not possible without the refspec.

By default, the Ansible git module fetches ``refs/heads/*``. So if the refspec is empty, the branches and tags of the repository (and the commit hashes in them) can be used as branch. Project updates of any type run an extra ``git fetch`` to pull the refspec from the remote.

For example: set up a project that allows branch override with one of the first two refspecs, use it in a job template that prompts for the branch, and launch the job template when a new pull request is created with the branch ``pull/N/head``. The job runs against that pull request.

For more information on the Ansible git module, see https://docs.ansible.com/ansible/latest/collections/ansible/builtin/git_module.html.
