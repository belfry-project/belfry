.. _ug_best_practices:

Best practices
--------------

.. index::
   single: best practices

Use source control
~~~~~~~~~~~~~~~~~~

.. index::
   pair: best practices; source control

Belfry can run playbooks that sit on the server, but it is better to keep your playbooks, roles and related files in source control. Then you have a record of when and why you changed the rules that automate your infrastructure, and you can share playbooks easily with other teams. See :ref:`ug_projects`.

Ansible file and directory structure
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: best practices; file and directory structure

Read the `Ansible tips and tricks <https://docs.ansible.com/ansible/latest/tips_tricks/index.html>`_ in the Ansible documentation. Projects should not expect to import roles or content from other projects. If you share roles between projects, install them from a requirements file (see :ref:`ug_galaxy`) or build them into your execution environment.

.. note::

   Playbooks should not use ``vars_prompt``, because Belfry does not answer prompts during a run. If you need to ask for input, use a survey instead. See :ref:`ug_surveys`.

.. note::

   Playbooks should not use ``pause`` without a timeout, because you cannot answer a pause in a running job. If you use ``pause``, set a timeout.

Do not rely on the current working directory of a job. Use the ``playbook_dir`` variable in your playbooks to find files next to the playbook.

Use dynamic inventory sources
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: best practices; dynamic inventory sources

If you have an external source of truth for your infrastructure, such as a cloud provider or a CMDB, set up an inventory source and sync it. Then your inventory is always up to date. See :ref:`inventory sources <ug_inventory_sources>`.

Variable management for inventory
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: best practices; variable inventory management

Keep variable data together with the host and group definitions in the inventory, rather than in ``group_vars/`` and ``host_vars/`` files. If you use inventory sources, Belfry can sync such variables into the database as long as **Overwrite variables** is not set on the source. When it is set, a sync removes the variables that the source does not provide.

Autoscaling
~~~~~~~~~~~

.. index::
   pair: best practices; autoscaling

Provisioning callbacks let a newly started host ask Belfry to configure it. They are useful for autoscaling and provisioning integrations. See :ref:`ug_provisioning_callbacks`.

Larger host counts
~~~~~~~~~~~~~~~~~~

.. index::
   pair: best practices; host counts, larger

To run on many hosts, set **Forks** on the job template to a larger value. This increases the number of hosts Ansible works on in parallel. Make sure the execution nodes have enough capacity. See :ref:`ug_job_slice` to split a job over several instances.

Continuous integration and deployment
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: best practices; integration, continuous
   pair: best practices; deployment, continuous

A continuous integration system, such as Jenkins, can start a job with a request to the API of a job template. The job template should not prompt for passwords. See :ref:`api_start` for how to use the API and :ref:`api_session_auth` for authentication. You can also start templates from commits and pull requests with webhooks. See :ref:`ug_webhooks`.
