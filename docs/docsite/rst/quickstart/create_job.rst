Create a job template
~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   single: job templates; creation

A job template combines a playbook from a project with an inventory, credentials and other settings needed to launch it.

#. Click **Templates**.
#. Click **Create template** and choose **Create job template**.
#. In **Name**, enter ``Quickstart job template``.
#. Set **Job type** to **Run**.
#. Select the **Inventory** ``Quickstart inventory``.
#. Select the **Project** ``Quickstart project``.
#. Select the **Playbook** ``debug.yml``.
#. In **Credentials**, select ``Quickstart machine credential``.
#. Click **Create job template**.

The playbook ``debug.yml`` prints a message and does not change anything.
For all settings of job templates, see :ref:`ug_JobTemplates`.
