.. _ug_credential_types:

Custom credential types
=======================

.. index::
   single: credential types

A superuser can define a custom credential type. A credential type describes which inputs a credential has (its *input configuration*) and how Belfry hands those inputs to a job or an inventory update (its *injector configuration*). For example, you can create a type that puts an API token for a third-party service into an environment variable that your playbook or inventory source reads.

Custom credentials can inject their values in these ways:

- Environment variables
- Ansible extra variables
- Files created from a template, for example ``.ini`` or ``.conf`` files that contain the credential values

You can attach one machine credential and several other credentials to a job template. Each credential must be of a different credential type: you cannot attach two credentials of the same type.

.. note::

    You are responsible for avoiding collisions in the names of the environment variables, extra variables and files that your credential type creates. Names that start with ``ANSIBLE_`` are reserved and Belfry rejects them as environment variables. A few more names, such as ``PATH``, ``PYTHONPATH`` and ``JOB_ID``, are also not allowed. Only superusers can create and edit credential types.

.. _ug_credential_types_galaxy:

Content sourcing from collections
---------------------------------

A credential of the type **Ansible Galaxy/Automation Hub API Token** (kind ``galaxy``) is a source for the collections listed in the ``requirements.yml`` of a project. Belfry uses it when a project update runs ``ansible-galaxy collection install``. See the Ansible documentation for `Configuring the ansible-galaxy client <https://docs.ansible.com/ansible/latest/user_guide/collections_using.html#configuring-the-ansible-galaxy-client>`_.

Galaxy credentials are attached to an organization, as an ordered list. The order is the order in which servers are asked for content, so it matters. The list is available through the API:

.. code-block:: none

    /api/v2/organizations/N/galaxy_credentials/

The organization details page shows the **Galaxy credentials** of an organization. The organization form does not edit them yet, so use the API to change the list. For how to use collections in a project, see :ref:`ug_collections_usage`. For organizations, see :ref:`ug_organizations_create`.

.. _ug_credential_types_list:

The credential types list
--------------------------

.. index::
   pair: credentials; getting started

Click **Credential Types** under **Access Management** in the navigation. The list shows all credential types, built-in and custom. A built-in type is marked **Read-only** on its page and cannot be changed. Click the name of a type to see its **Input configuration** and **Injector configuration**. Both are shown as YAML or JSON.

The API exposes the type of a credential. You can filter credentials by type, for example by its namespace:

.. code-block:: none

    $ curl "https://belfry.example.org/api/v2/credentials/?credential_type__namespace=ssh"

Create a credential type
------------------------

.. index::
   pair: credential types; creating new

1. Click **Credential Types** under **Access Management** and click **Create credential type**.

2. Enter a **Name** (required) and a **Description**.

3. In **Input configuration**, enter the input schema. It defines the ordered fields of the credential. YAML and JSON are both accepted. For example:

   .. code-block:: yaml

      fields:
        - type: string
          id: username
          label: Username
        - type: string
          id: password
          label: Password
          secret: true
      required:
        - username
        - password

   This is the same in JSON:

   .. code-block:: json

      {
        "fields": [
          {"type": "string", "id": "username", "label": "Username"},
          {"type": "string", "id": "password", "label": "Password", "secret": true}
        ],
        "required": ["username", "password"]
      }

   A field can have these keys:

   - ``id`` (required): the name that templates use to refer to the value. It can contain letters, digits and underscores, and cannot start with a digit. It must be unique within the type. ``tower`` is reserved.
   - ``label`` (required): the text shown in the credential form.
   - ``help_text``: a short description shown in the form.
   - ``type``: ``string`` (the default) or ``boolean``.
   - ``default``: a default value. It must match the type.
   - ``choices``: a list of allowed values, shown as a selection list. Only for ``string`` fields.
   - ``format``: ``ssh_private_key`` or ``url``, to check the value. Only for ``string`` fields.
   - ``secret``: if ``true``, the value is stored encrypted and not shown again. Only for ``string`` fields.
   - ``multiline``: if ``true``, the form shows a multi-line text area. Only for ``string`` fields.

   ``required`` lists the ids of fields that must be filled in.

   Custom types do not support ``ask_at_runtime`` (prompt on launch) or ``dependencies``.

4. In **Injector configuration**, describe what Belfry injects when a job uses a credential of this type. The values are `Jinja2 <https://jinja.palletsprojects.com/>`_ templates. Use ``{{ field_id }}`` to insert the value of an input. There are three kinds of injectors:

   - ``env``: environment variables.
   - ``extra_vars``: Ansible extra variables.
   - ``file``: files that Belfry writes into a temporary directory for the job.

   Example:

   .. code-block:: json

      {
        "file": {
          "template": "[mycloud]\ntoken={{ api_token }}"
        },
        "env": {
          "THIRD_PARTY_CLOUD_API_TOKEN": "{{ api_token }}"
        },
        "extra_vars": {
          "some_extra_var": "{{ username }}:{{ password }}"
        }
      }

   Extra variables are not injected into inventory updates.

5. Click **Create credential type**.

Your new type now appears in the **Credential type** list of the credential form. See :ref:`ug_credentials_add`.

Injecting files
~~~~~~~~~~~~~~~

The ``file`` injector writes a file, readable only by the job, and gives you its path in the ``tower.filename`` variable. Use that variable in ``env`` or ``extra_vars`` to tell the tool where the file is.

.. code-block:: json

    {
      "file": {
        "template": "[mycloud]\ntoken={{ api_token }}"
      },
      "env": {
        "MY_CLOUD_INI_FILE": "{{ tower.filename }}"
      }
    }

The job gets a temporary file with this content, and the environment variable ``MY_CLOUD_INI_FILE`` holds its absolute path:

.. code-block:: none

    [mycloud]
    token=SOME_TOKEN_VALUE

To write more than one file, give each template a name in the form ``template.<name>``. Then refer to the paths as ``tower.filename.<name>``. You cannot mix the plain ``template`` and the named form in one type.

Inputs:

.. code-block:: json

    {
      "fields": [
        {"id": "cert", "label": "Certificate", "type": "string"},
        {"id": "key", "label": "Key", "type": "string"}
      ]
    }

Injectors:

.. code-block:: json

    {
      "file": {
        "template.cert_file": "[mycert]\n{{ cert }}",
        "template.key_file": "[mykey]\n{{ key }}"
      },
      "env": {
        "MY_CERT_INI_FILE": "{{ tower.filename.cert_file }}",
        "MY_KEY_INI_FILE": "{{ tower.filename.key_file }}"
      }
    }

Belfry checks the injector configuration when you save it. It rejects templates that use an undefined field, templates with a syntax error and environment variable names that are not allowed.

Edit and delete a credential type
---------------------------------

Open a custom credential type and click **Edit credential type**. You cannot change the inputs of a type that credentials already use. Create a new type instead. You can delete a type only when no credential uses it.

For how to create a credential from a type, see :ref:`ug_credentials`.
