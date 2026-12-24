.. _ug_credentials:

Credentials
===========

.. index::
   single: credentials

Credentials hold the secrets that Belfry needs to do its work: to log in to the machines a job runs against, to fetch a project from source control, to unlock a vault, to pull an execution environment image, or to talk to an inventory source or a Kubernetes cluster.

You can let users and teams use a credential without showing them its secret. If a person moves to another team or leaves the organization, you do not have to change the keys on your systems, because that person never saw them.

.. note::

    Belfry encrypts passwords and key material in its database and never returns them through the API. A secret field is shown as ``$encrypted$`` when you read a credential.

.. _how_credentials_work:

How credentials work
--------------------

.. index::
   pair: credentials; how they work

Belfry connects to remote hosts with SSH (or the Windows equivalent). The key is decrypted just before the job starts and is passed to SSH through a named pipe, so it is never written to disk in readable form.

If you use a password, Belfry answers the password prompt with the decrypted password.

Credentials that you add to a team can be used by every member of the team. Credentials that you add to a user can be used only by that user.

Open the credentials list
-------------------------

.. index::
   pair: credentials; getting started

Click **Credentials** under **Access Management** in the navigation. The list shows the credentials you are allowed to see and can be searched and sorted. Each row has the name and the credential type.

Click the name of a credential to open it. These tabs are available:

- **Details**: name, description, organization, credential type and the non-secret inputs. Secret inputs are not shown.
- **Job Templates**: the job templates that use this credential.
- **Team Access** and **User Access**: the teams and users that have a role on this credential. The credential roles are **Admin**, **Use** and **Read**. *Use* lets a person select the credential in a job template or other resource. See :ref:`rbac-ug` for how roles work.

.. note::

    Roles that were given on a credential stay with it when you move the credential to another organization.

Use the row actions or the toolbar to edit, copy and delete credentials. A copy is named after the original with a time stamp added.

.. _ug_credentials_add:

Create a credential
-------------------

.. index::
   pair: credentials; adding new

1. Click **Credentials** under **Access Management** and click **Create credential**.

2. Enter a **Name** (required) and, optionally, a **Description**.

3. Choose an **Organization**. It is optional for most credential types. It is required for an Ansible Galaxy/Automation Hub API token.

4. Choose the **Credential type**. The form shows a **Type Details** section with the inputs of that type. You cannot change the credential type of a credential after it has been saved, because this could break the resources that use it.

5. Fill in the inputs. See :ref:`ug_credentials_cred_types` for the inputs of each type.

6. Click **Create credential**.

To change a credential later, click **Edit credential**. A secret that is already saved is not shown. The field displays **ENCRYPTED** and is locked. Click **Replace** to type a new value, or **Revert** to go back to the saved value. Fields that you leave locked keep their saved value.

.. _ug_credentials_prompt:

Prompt on launch
~~~~~~~~~~~~~~~~

.. index::
   pair: credentials; prompt on launch

Some secret inputs have a **Prompt on launch** checkbox. If you select it, the input is not stored and Belfry asks for it every time a job that uses the credential is launched. In the launch dialog this is the **Credential Passwords** step. Use it when you do not want to keep a password in Belfry.

These inputs have the checkbox:

- Machine: **Password**, **Private Key Passphrase** and **Privilege Escalation Password**
- Vault: **Vault Password**

Custom credential types do not support **Prompt on launch**.

Testing a credential
~~~~~~~~~~~~~~~~~~~~

The credential form has a **Test** button, but it only works for credentials that read their secrets from an external secret management system. Belfry does not include such credential types, so the button is of no use for the types below.

.. _ug_credentials_cred_types:

Credential types
----------------

.. index::
   single: credentials; types
   single: credential types

Belfry includes these credential types. You can add your own types as described in :ref:`ug_credential_types`.

.. contents::
    :local:

Machine
~~~~~~~

.. index::
   pair: credentials; machine

Machine credentials are used to log in to the hosts a playbook runs on. Enter the following:

- **Username**: the user to log in as.
- **Password**: the password for the login. Select **Prompt on launch** to be asked for it at launch.
- **SSH Private Key**: the private key, in text form.
- **Signed SSH Certificate**: an optional signed certificate for the key.
- **Private Key Passphrase**: the passphrase of the key, if it has one. Select **Prompt on launch** to be asked for it at launch.
- **Privilege Escalation Method**: how to become another user on the host, for example ``sudo`` or ``su``. This is the same as the ``--become-method`` option of Ansible. Choose a value from the list or type your own.
- **Privilege Escalation Username**: the user to become.
- **Privilege Escalation Password**: the password for privilege escalation. Select **Prompt on launch** to be asked for it at launch.

Belfry only accepts a private key passphrase if the key is encrypted.

Source Control
~~~~~~~~~~~~~~

.. index::
   pair: credentials; source control

Source Control credentials are used by projects to fetch content from a version control system. Enter the following:

- **Username** and **Password**: for access with a user name and password. For many hosting services you must use an access token as the password.
- **SCM Private Key**: a private key for access over SSH.
- **Private Key Passphrase**: the passphrase of the key, if it has one.

Vault
~~~~~

.. index::
   pair: credentials; vault

Vault credentials let jobs decrypt Ansible Vault content.

- **Vault Password** (required): the password. Select **Prompt on launch** to be asked for it at launch.
- **Vault Identifier**: an optional vault ID, the same as the ``--vault-id`` option of Ansible. Use it when a job needs more than one vault password. You cannot change the identifier after you save the credential.

Network
~~~~~~~

.. index::
   pair: credentials; network

Network credentials are for network devices. Belfry passes them to Ansible as the ``ANSIBLE_NET_*`` environment variables.

- **Username** (required) and **Password**
- **SSH Private Key** and **Private Key Passphrase**
- **Authorize**: select it if the device needs an authorize step. When selected, you can also enter the **Authorize Password**.

Ansible Automation Platform
~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: credentials; Ansible Automation Platform

This credential lets a job talk to an Ansible Automation Platform (or Belfry) server, for example with the ``awx.awx`` collection. The type is listed as **Red Hat Ansible Automation Platform**.

- **Red Hat Ansible Automation Platform** (required): the base URL of the server.
- **Username** and **Password**: the login.
- **Verify SSL**: select it to verify the TLS certificate of the server.
- **Request Timeout**: seconds to wait for a request. The default is ``10``.

Belfry gives these values to the job as environment variables (``CONTROLLER_HOST``, ``CONTROLLER_USERNAME``, ``CONTROLLER_PASSWORD``, ``CONTROLLER_VERIFY_SSL``, ``CONTROLLER_REQUEST_TIMEOUT``, and the ``TOWER_*`` and ``AAP_*`` forms of the same) and as the extra variables ``aap_hostname``, ``aap_username``, ``aap_password``, ``aap_request_timeout`` and ``aap_validate_certs``. The same type is used as the credential of an inventory source that reads from another server.

OpenShift or Kubernetes API Bearer Token
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: credentials; kubernetes
   pair: credentials; openshift

This credential is used by container groups to start job pods, and by jobs that call the Kubernetes API.

- **OpenShift or Kubernetes API Endpoint** (required): the URL of the API server.
- **API authentication bearer token** (required): the token.
- **Verify SSL**: on by default.
- **Certificate Authority data**: the CA certificate in PEM form, if the API server uses a private CA.

Container Registry
~~~~~~~~~~~~~~~~~~

.. index::
   pair: credentials; container registry

Container Registry credentials let Belfry pull an execution environment image from a registry that needs a login. Select the credential in the **Registry credential** field of the execution environment. See :ref:`ug_execution_environments`.

- **Authentication URL** (required): the registry host. The default is ``quay.io``.
- **Username**
- **Password or Token**
- **Verify SSL**: on by default.

Ansible Galaxy/Automation Hub API Token
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: credentials; galaxy

This credential tells Belfry where to download collections from when a project update runs ``ansible-galaxy collection install``. See :ref:`ug_credential_types` for how these credentials are attached to an organization.

- **Galaxy Server URL** (required): the URL of the Galaxy or Automation Hub server.
- **Auth Server URL**: the token endpoint of a Keycloak server, if the server uses single sign-on for tokens.
- **API Token**: the token. It is optional for public servers.

This type needs an organization.

Other credentials
~~~~~~~~~~~~~~~~~

Belfry does not include credential types for cloud providers, for tokens of code hosting services, or for external secret management systems. If you need one, create a custom credential type that injects the values your playbook or inventory source needs. See :ref:`ug_credential_types`.
