.. _ag_start:

==================================
Administering Belfry on Kubernetes
==================================

This guide is for administrators who run Belfry on Kubernetes, installed with `belfry-operator <https://github.com/belfry-project/belfry-operator>`_ or the `Helm chart <https://github.com/belfry-project/helm-charts>`_. It covers the product itself: settings, instance and container groups, capacity, logging, metrics, cleanup, sessions, secrets and troubleshooting.

What it does not cover:

- Installing, upgrading, migrating from AWX and backing up and restoring are in the `Belfry guides <https://belfry-project.github.io/docs/>`_. Settings of the Kubernetes objects (resource requests, scheduling, TLS, the database) are parameters of the ``AWX`` custom resource and are described in the `Operator reference <https://belfry-project.github.io/docs/operator/>`_.
- Login methods and API tokens are not in this guide yet. Belfry currently has local users with a username and password only, and no API tokens; see `Belfry vs AWX <https://belfry-project.github.io/>`_. Pages for OIDC login and API tokens are planned together with those features, as ``administration/authentication`` (login methods) and ``administration/tokens`` (API tokens).

Belfry keeps the names of AWX for its commands, settings and API paths: the CLI is ``awx-manage``, the API is under ``/api/v2/`` and the custom resource is ``AWX`` in the API group ``awx.ansible.com``.

.. note::

   Commands in this guide run inside the pods. Replace ``<name>`` with the name of your ``AWX`` resource and add ``-n <namespace>``. For example, ``kubectl exec -it deploy/<name>-task -c <name>-task -- awx-manage list_instances``.

.. toctree::
   :maxdepth: 2

   configure_awx
   containers_instance_groups
   capacity
   logging
   metrics
   performance
   management_jobs
   proxies
   session_limits
   secret_handling
   security_best_practices
   ../rest_api/awx-manage
   troubleshooting
