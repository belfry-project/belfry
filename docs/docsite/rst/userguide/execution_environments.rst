.. _ug_execution_environments:

Execution environments
======================

.. index::
   single: execution environment
   pair: add; execution environment
   pair: jobs; add execution environment

All jobs in Belfry run in a container. The container image that a job runs in is called an *execution environment*. It holds Ansible, ``ansible-runner``, the Python libraries, system packages and collections that the job needs. Because every job starts from the same image, runs are reproducible and do not depend on what is installed on the Belfry server.

Default execution environment
-----------------------------

Belfry installs with a default image, ``ghcr.io/belfry-project/belfry-ee``. It is based on AlmaLinux 10 and is built from the ``belfry-ee`` repository. A released version of Belfry uses the image with the same version tag. Other builds use the ``main`` tag.

The installer registers two execution environments:

- **AWX EE (latest)**: a global execution environment with the default image. Job templates and other resources can select it. The name is kept from earlier versions so that existing job templates keep working.
- **Control Plane Execution Environment**: a *managed* execution environment with the same image. Belfry uses it for project updates and system jobs. It is managed, so you cannot edit it.

For more about the image, see :ref:`ug_ee_reference`.

Which execution environment a job uses
--------------------------------------

Belfry picks the first of these that is set:

1. The execution environment of the job template (or of the inventory source or other resource that starts the job).
2. The execution environment of the project that the job uses.
3. The execution environment of the organization of the job.
4. The execution environment of the organization of the inventory that the job uses.
5. The **Global default execution environment**, set in **Settings** > **System**.
6. A global execution environment that uses an image from the installation defaults, such as **AWX EE (latest)**.
7. Any other global execution environment.

Project updates always use the control plane execution environment, whatever you configure.

Add an execution environment
----------------------------

.. index::
   pair: execution environment; adding new

Users who have the *Execution environment admin* role of an organization can create execution environments in that organization. Only superusers can create global ones.

1. Click **Execution Environments** under **Infrastructure** in the navigation and click **Create execution environment**.

2. Fill in the form:

   - **Name** (required)
   - **Image** (required): the full location of the image, with registry, name and tag, for example ``ghcr.io/belfry-project/belfry-ee:latest`` or ``registry.example.org/team/my-ee:1.0``.
   - **Pull**: when to pull the image before a job runs. If you leave it empty, the container runtime decides.

     - **Always pull container before running.** (``always``)
     - **Only pull the image if not present before running.** (``missing``)
     - **Never pull container before running.** (``never``)

   - **Description**
   - **Organization**: the organization that owns this execution environment. Leave it empty to make the execution environment available to everyone.
   - **Registry credential**: if the registry needs a login, select a credential of the type *Container Registry*. See :ref:`ug_credentials_cred_types`. Belfry needs a host, a username and a password in that credential.

3. Click **Create execution environment**.

Use an execution environment
----------------------------

Select the execution environment in the **Execution environment** field of a job template, a project, an organization or an inventory source. See :ref:`ug_JobTemplates` for the template form.

An execution environment owned by an organization can only be used by resources of that organization. People who run jobs need the *Read* role on the execution environment, or the global one.

Open an execution environment from the list to see its **Details** and the **Templates** that use it. The **Team Access** and **User Access** tabs show who has a role on it. The list also has row actions to copy and delete an execution environment.

.. _ug_build_ees:

Build your own execution environment
------------------------------------

Build a custom image when your playbooks need other collections, Python packages or system packages than the default image has. Use `ansible-builder <https://ansible.readthedocs.io/projects/builder/en/latest/>`_ for this.

1. Write an ``execution-environment.yml`` file. The ``belfry-ee`` repository is a good starting point. See :ref:`ug_ee_reference`.

2. Build the image:

   .. code-block:: none

      ansible-builder build -v3 -t registry.example.org/team/my-ee:1.0

3. Push the image to a registry that the Belfry nodes can reach.

4. Add the execution environment in Belfry as described above.

The `Ansible Builder documentation <https://ansible.readthedocs.io/projects/builder/en/latest/definition/>`_ describes the definition file in detail.

Execution environment mount options
-----------------------------------

.. index::
   pair: mount options; execution environment
   pair: system trust store; execution environment

Rebuilding an execution environment is one way to add certificates. Inheriting them from the host is more convenient.

You can set which host paths are mounted into the job container in **Settings** > **Job**, in the **Paths to expose to isolated jobs** field. Enter one path per line, in the format ``HOST-DIR[:CONTAINER-DIR[:OPTIONS]]``. This follows the volume syntax of Podman. See the `Podman documentation <https://docs.podman.io/en/latest/markdown/podman-run.1.html#volume-v-source-volume-host-dir-container-dir-options>`_.

If you add files in ``/etc/ssh/`` to a custom image, you may get SSH errors. For example, mounting ``/etc/ssh/ssh_config.d:/etc/ssh/ssh_config.d:O`` works, but the file ownership is not mapped correctly.
