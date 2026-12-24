.. _ag_secret_handling:

Secret handling
===============

.. index::
   pair: secret key; handling

Belfry handles three kinds of secrets.

Passwords of local users
------------------------

Local users are stored with a hashed password. Belfry uses Django's default password hashers, whose first (and so the one used for new passwords) is PBKDF2 with SHA-256. Belfry has no setting for this, so the Django default applies. To enforce rules for new passwords, add Django's ``AUTH_PASSWORD_VALIDATORS`` to a settings file with ``extra_settings_files`` (see :ref:`ag_configure_awx`). For example:

.. code-block:: python

   AUTH_PASSWORD_VALIDATORS = [
       {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
       {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
       {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
       {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
   ]

To reset the password of a user from the command line, run ``awx-manage update_password --username=<name> --password=<new password>`` in a pod. The password of the initial administrator is in the secret ``<name>-admin-password`` (or the secret you set with ``admin_password_secret``); see the `Operator reference <https://belfry-project.github.io/docs/operator/>`_.

Secrets for the operation of Belfry
-----------------------------------

On Kubernetes the operator keeps the secrets that Belfry itself needs in Kubernetes ``Secret`` objects and mounts them into the pods:

``<name>-secret-key``
   The ``SECRET_KEY`` (mounted as ``/etc/tower/SECRET_KEY``), which encrypts the secrets in the database (below). **If it is lost or changed, every encrypted value in the database becomes unreadable**: credentials, notification passwords, and settings such as ``LOG_AGGREGATOR_PASSWORD``. Never delete this secret, include it in your backups, and pass your own with ``secret_key_secret`` if you manage your cluster with GitOps. The operator generates it once, if it does not exist.

``<name>-postgres-configuration``
   The host, port, database name, user and password of the database (and, for an external database, its settings). Mounted as ``/etc/tower/conf.d/credentials.py``.

``<name>-broadcast-websocket``
   The shared secret for the connections between the pods that relay websocket messages.

``<name>-receptor-ca`` and the Receptor work signing secret
   The certificate authority and signing key of the Receptor mesh.

``<name>-admin-password``
   The password of the initial administrator.

Everyone who can read these secrets in the cluster can read the secrets of Belfry: restrict access to the namespace with Kubernetes RBAC, and encrypt the secrets at rest in the cluster (``EncryptionConfiguration``) or use an external secret manager.

.. warning::

   Replacing the ``SECRET_KEY`` is dangerous. Make a full backup of the database and of the secret ``<name>-secret-key`` first (see the `backup and restore guide <https://belfry-project.github.io/docs/backup-restore/>`_); without the matching key, the encrypted values cannot be recovered.

The command ``awx-manage regenerate_secret_key`` re-encrypts all secrets in the database with a new key in one transaction and prints that key; ``--use-custom-key`` takes the key from the environment variable ``TOWER_SECRET_KEY`` instead. How to put the new key into a Kubernetes installation without a mismatch between the database and the secret has not been verified, so this guide gives no procedure for it. Ask in a `Belfry issue <https://github.com/belfry-project/belfry/issues>`_ before you do this.

Secrets for automation
----------------------

Belfry stores a variety of secrets in the database: the secret fields of all credential types (passwords, keys, tokens), the passwords of notification templates, password-type survey answers and secret settings. They are encrypted with AES-256 in CBC mode (a variant of Fernet with a 256-bit key and HMAC with SHA-256 for authentication). The key for each value is derived with SHA-512 from the ``SECRET_KEY``, the name of the field and the database id of the object, so a value cannot be decrypted after it was moved to another row. The values are not readable through the API: it shows ``$encrypted$`` instead.

When a playbook uses a secret, add ``no_log: true`` to the task so that the value is not written to the job output.

Connection security
-------------------

Inside the pods, Belfry connects to PostgreSQL over TCP with a password (see the database parameters in the `Operator reference <https://belfry-project.github.io/docs/operator/>`_ for TLS to an external database) and to Redis over a Unix socket in the pod. The connection to Belfry is HTTPS at the ingress or route; configure the certificate there or with the operator's TLS parameters. Connections to managed hosts use the usual mechanisms (SSH, WinRM, TLS) and the configuration of the execution environment.
