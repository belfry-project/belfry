.. _ug_ee_reference:

Execution environment reference
===============================

The default execution environment image of Belfry is built from the `belfry-ee <https://github.com/belfry-project/belfry-ee>`_ repository. It is published as ``ghcr.io/belfry-project/belfry-ee``, with the tags ``latest``, ``main`` and ``main-<sha>``, and a tag for each release.

The image is built with ``ansible-builder`` from the ``execution-environment.yml`` file in that repository. The inputs are pinned so that a build can be reproduced:

- The base image is AlmaLinux 10, pinned by digest. The build also installs the security updates published after that digest.
- Python 3.14 is the interpreter of the image.
- ``ansible-core`` and ``ansible-runner`` are installed with pip.
- Collections for the inventory sources and common targets are installed at exact versions: ``amazon.aws``, ``azure.azcollection``, ``google.cloud``, ``openstack.cloud``, ``community.vmware``, ``ovirt.ovirt``, ``theforeman.foreman``, ``kubernetes.core``, ``kubevirt.core``, ``redhatinsights.insights``, ``ansible.posix`` and ``ansible.windows``.
- System packages include ``git``, ``git-lfs``, ``subversion``, ``rsync``, ``sshpass``, ``unzip`` and ``podman-remote``.
- Python packages include ``awxkit`` (the version of the latest Belfry release), ``ansible-sign``, ``ncclient``, ``paramiko``, ``pywinrm`` and ``pypsrp``, with Kerberos support.

The list of collections and packages changes between releases. Open the ``execution-environment.yml`` of the tag you use to see the exact content.

Build it yourself
-----------------

Install `ansible-builder <https://ansible-builder.readthedocs.io/en/stable/installation/>`_, then run this in the root of the repository:

.. code-block:: none

   ansible-builder build -v3 -t ghcr.io/belfry-project/belfry-ee

The container runtime is Podman by default. Add ``--container-runtime=docker`` to use Docker.

Use the image outside Belfry
----------------------------

To test a playbook with ``ansible-runner`` in the same image, put these settings in the ``env/settings`` file of the private data directory:

.. code-block:: yaml

   ---
   container_image: image-name
   process_isolation_executable: podman # or docker
   process_isolation: true
