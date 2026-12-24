Create a credential
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   single: credentials; create

A credential holds secrets such as passwords and SSH keys that Belfry uses to connect to hosts.
A job template can use credentials without showing the secrets to the users who launch it.

#. Open **Access Management** and click **Credentials**.
#. Click **Create credential**.
#. In **Name**, enter ``Quickstart machine credential``.
#. Select the **Organization** ``Quickstart``.
#. Set **Credential type** to **Machine**.
#. Under **Type Details**, enter a **Username**.
#. Click **Create credential**.

The playbook in this tutorial connects to the local machine and does not use the credential.
The job template in a later step still has it, to show how credentials are attached.
For a real host, enter the user name and a password or an SSH private key that can log in to the host.
See :ref:`ug_credentials` for all credential types.
