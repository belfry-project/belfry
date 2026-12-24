Launch the job
~~~~~~~~~~~~~~~~~~

.. index::
   pair: job templates; launch

Launch the job template from the **Templates** list with the **Launch template** action of its row, or from the template page.

Belfry opens the job.
The **Output** tab shows the output while the job runs, and the **Details** tab shows the settings and the status.
When the job has finished, its status is **Successful**, and the output ends with a recap for ``localhost``.

Look at the result in these places:

- **Jobs** lists all jobs with their status.
  Filter and sort the list as described in :ref:`ug_search`.
- **Overview** shows resource counts, the job activity of the past weeks, and the recently finished jobs, projects and inventories.
  Your job is now counted there.
- The **Jobs** tab of the host ``localhost``, under **Infrastructure** and **Hosts**, lists the jobs that ran on it.
  The **Overview** tab of a host shows its groups, facts and last jobs in one place; see :ref:`api_host_overview` for the API behind it.

To keep a job that ran a playbook directly from a project, open the job and use **Save as job template**.
This action is only shown for jobs started with **Run playbook** on a project.

Where to go next
^^^^^^^^^^^^^^^^

- :ref:`The user guide <ug_start>` describes every resource in detail.
- :ref:`The REST API documentation <api_start>` describes the API.
- :doc:`../relnotes` lists the changes in each release.
