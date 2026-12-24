.. _ag_proxies:

Proxies
=======

.. index::
   single: proxy
   single: reverse proxy
   single: load balancer

Belfry can be involved with a proxy in two ways: a reverse proxy or load balancer in front of Belfry, and an HTTP proxy that jobs have to use to reach the internet.

Behind a reverse proxy or load balancer
---------------------------------------

Belfry uses the address of the client, for example in the log message for API errors (``remote_addr``). Behind a proxy that address is the one of the proxy, unless you tell Belfry which header carries the real address. Two settings (category ``system``) do that:

``REMOTE_HOST_HEADERS``
   The list of headers and request keys that are searched, in order, for the address of the client. The default is ``REMOTE_ADDR`` and ``REMOTE_HOST``. Behind a proxy that sets ``X-Forwarded-For``, use ``HTTP_X_FORWARDED_FOR``, ``REMOTE_ADDR``, ``REMOTE_HOST``.

``PROXY_IP_ALLOWED_LIST``
   The addresses of the proxies from which Belfry trusts the headers in ``REMOTE_HOST_HEADERS``. When the list is empty (the default) the headers are trusted from everyone, so a client can fake its address. When you set it to the addresses of your ingress controller or load balancer, the forwarded headers of requests that do not come through one of them are ignored.

The nginx in the web pod passes ``X-Forwarded-For`` on, and sets ``X-Forwarded-Proto``. Both settings can be changed in the API.

If you terminate TLS at the proxy and the browser reaches Belfry over HTTPS but the proxy talks HTTP to the pod, the login can fail with a CSRF error: add the public URL (for example ``https://belfry.example.com``) to the file setting ``CSRF_TRUSTED_ORIGINS`` with ``extra_settings`` (see :ref:`ag_configure_awx`). See also :ref:`ag_troubleshooting`.

Proxies for jobs
----------------

Jobs, inventory updates and project updates run in the execution environment. Give them the proxy explicitly, with the standard variables in the setting ``AWX_TASK_ENV`` (category ``jobs``):

.. code-block:: bash

   curl -u admin -X PATCH -H 'Content-Type: application/json' \
     -d '{"AWX_TASK_ENV": {"HTTPS_PROXY": "http://proxy.example.com:3128", "NO_PROXY": "127.0.0.1,localhost,.example.com"}}' \
     https://belfry.example.com/api/v2/settings/jobs/

``AWX_TASK_ENV`` is also used for the notifications that Belfry sends. ``GALAXY_TASK_ENV`` sets variables only for ``ansible-galaxy`` in project updates, which is useful if Galaxy needs a proxy but your Git server does not.

The Belfry pods themselves need the proxy when they pull things from outside the cluster, for example for webhook notifications or the Receptor. Use ``task_extra_env`` and ``web_extra_env`` of the ``AWX`` resource to set ``HTTP_PROXY``, ``HTTPS_PROXY`` and ``NO_PROXY`` in those containers (see the `Operator reference <https://belfry-project.github.io/docs/operator/>`_). Playbooks can also set proxy variables in the inventory or in the job template's extra variables.

Credentials do not flow through a jump host that Ansible reaches with ``ProxyCommand``: they are only used for the final host. Put the connection to the jump host in the ``ansible_ssh_common_args`` of the inventory, with a key that the execution environment can read.
