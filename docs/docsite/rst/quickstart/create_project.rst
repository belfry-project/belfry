Create a project
~~~~~~~~~~~~~~~~~~~

.. index::
   single: projects; create

A project is a collection of Ansible playbooks.
You can store playbooks in a source control system, which is the recommended way, or in a directory on the Belfry server.
This tutorial uses a public Git repository, so no source control credential is needed.

#. Click **Projects**.
#. Click **Create project**.
#. In **Name**, enter ``Quickstart project``.
#. Select the **Organization** ``Quickstart``.
#. Set **Source control type** to **Git**.
#. In **Source control URL**, enter ``https://github.com/ansible/test-playbooks``.
#. Leave **Source control branch/tag/commit** empty to use the default branch.
#. Click **Create project**.

Belfry starts a project update, which fetches the repository.
The project page shows the **Last job status**.
Wait until it is **Successful** before you continue.
If the update fails, open the job from the **Jobs** list and read its output, for example to check whether the server can reach ``github.com``.

You can fetch the project again at any time with **Sync project** on the project page.
You can also run a single playbook of a project directly, without a job template.
See :ref:`api_launch_playbook` and the **Run playbook** action of a project.
For all project settings, see :ref:`ug_projects`.
