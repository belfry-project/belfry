.. _ag_security_best_practices:

Security best practices
=======================

.. index::
   single: security

Belfry runs automation with credentials that can reach your whole infrastructure. The following practices apply to a Kubernetes installation. To report a vulnerability, see the `security policy <https://github.com/belfry-project/.github/blob/main/SECURITY.md>`_ (never in a public issue); the Belfry guides have a `security page <https://belfry-project.github.io/docs/security/>`_ about images and the supply chain.

Know what Belfry does
---------------------

Once a playbook is launched, the playbook, the inventory and the credentials that Belfry gives to Ansible are the source of truth. Policies for what may run (review of playbooks, approvals) have to be enforced before the job starts: use source control with mandatory review for the projects, and let approval tools call the Belfry API.

Choose a strong password for the initial administrator, and do not expose Belfry on the open internet if you do not need to.

Limit access
------------

- Keep the number of **system administrators** (superusers) as small as possible. A system administrator can change every inventory, project and credential.
- Use organizations, teams and roles to give each person the lowest access they need, and give permissions to teams, not to individual users. Use the role-based access control that comes with Belfry and do not bypass it.
- Do not let users have access to the cluster namespace of Belfry. Anyone who can ``exec`` into a pod or read the secrets can read the secrets of Belfry (see :ref:`ag_secret_handling`).
- Use different credentials for different automation, and different ones from those that administrators use by hand, so the effect of one leaked key is small and the audit is easy. Where possible, restrict a key on the target host (for example by source address).

Run jobs safely
---------------

- Jobs run in the execution environment you choose. Use images that you know (see the `guide on execution environments <https://belfry-project.github.io/docs/execution-environments/>`_).
- Think about who may use instance groups and container groups, and keep the service account of a container group limited to its namespace (see :ref:`ag_ext_exe_env`).
- Do not give the task pod extra privileges (the operator has a parameter for a privileged task pod) unless a job really needs them.
- Notifications may only go to public addresses by default. ``NOTIFICATION_IP_ALLOW_LIST`` (category ``system``) lists the internal addresses, networks or hostnames that notifications may use.

Audit and logging
-----------------

Belfry records every change in the activity stream (the ``/api/v2/activity_stream/`` endpoint) and the logs of the pods. Send them to a central log system so they stay available when a pod is replaced (see :ref:`ag_logging`).

Sessions and passwords
----------------------

Keep the defaults ``SESSION_COOKIE_SECURE`` and ``CSRF_COOKIE_SECURE`` (on), set a suitable idle time and, if you want, a limit on sessions per user (see :ref:`ag_session_limits`), and enforce a password policy (see :ref:`ag_secret_handling`).
