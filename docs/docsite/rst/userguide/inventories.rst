.. _ug_inventories:

***********
Inventories
***********

.. index::
   single: inventories

An inventory is a collection of hosts against which jobs can be launched, like an Ansible inventory file. Inventories are divided into groups, and the groups contain the hosts. You can enter hosts and groups manually, import them from a project, or sync them from an inventory source.

Belfry has three kinds of inventory:

-  **Inventory**: A standard inventory with its own groups, hosts and sources.
-  **Smart inventory**: A set of hosts from other inventories, selected by a stored search (see :ref:`ug_inventories_smart`).
-  **Constructed inventory**: A new inventory built from one or more input inventories, with groups and variables made by Jinja2 expressions (see :ref:`ug_inventories_constructed`).

The **Inventories** page (under **Infrastructure** in the navigation) lists the inventories you can see. You can search and sort the list. For each inventory it shows:

-  **Name**: Click it to open the inventory.
-  **Description**.
-  **Status**: Only for standard inventories. *Disabled* means the inventory has no inventory source. *Successful* or *Error* is the result of the sync of its sources.
-  **Type**: Inventory, Smart inventory or Constructed inventory.
-  **Organization**: The organization the inventory belongs to.
-  **Created** and **Modified**.

The row actions are **Edit inventory**, **Copy inventory** and **Delete inventory**. Copying an inventory also copies its hosts, groups and instance groups.

Inside an inventory, the tabs are **Details**, **User Access**, **Team Access**, **Groups** (not for smart inventories), **Hosts**, **Sources** (only for standard inventories), **Jobs** and **Job Templates**.

.. _ug_inventories_smart:

Smart inventories
=================

.. index::
   pair: inventories; smart

A smart inventory is a collection of hosts defined by a stored search, the host filter. It can be used in job runs like a standard inventory. A smart inventory has the kind ``smart`` and a ``host_filter``.

.. note::

  Smart inventories are deprecated in favor of constructed inventories (see :ref:`ug_inventories_constructed`).

How smart inventories behave:

-  The hosts are not copied. They are found when you look at the inventory. They come from the other inventories of the organization of the smart inventory.
-  If more than one matching host has the same name, only one of them is included (the one with the lowest ID).
-  You cannot create hosts or groups in a smart inventory, and its hosts cannot be edited from it.
-  Only an administrator of the organization can change the host filter, because it decides which hosts of other inventories are included. The administrator of the smart inventory can change its name, description and variables, and can delete it.
-  You can give other users roles like *use* and *ad hoc* on the smart inventory. This gives no special access to the hosts themselves, which live in other inventories.
-  Smart inventories remember which hosts belong to them. This is updated every time a job runs against the smart inventory. An administrator can set ``AWX_REBUILD_SMART_MEMBERSHIP`` to ``true`` in the settings file to also update it when hosts or smart inventories are added, changed or deleted.

.. _ug_host_filters:

Host filter syntax
------------------

The same host filter syntax is used in the **Smart host filter** of a smart inventory and in the ``host_filter`` query parameter of ``/api/v2/hosts/``.

A filter is made of terms in the form ``key=value``. Combine terms with ``and`` and ``or``, and group them with parentheses. Use double quotes around a value (or key) that contains spaces, parentheses or ``=``, or to make a number or ``true``, ``false`` and ``null`` a text value.

The key can be:

-  A field of the host, or of a related object, written in the same way as in API search filters: ``name=localhost``, ``name__icontains=web``, ``inventory__name=Production``, ``groups__name=east``. Use ``__`` to follow a relation.
-  ``search``: matches the value in the name or the description of the host (case-insensitive, partial match). ``<relation>__search`` does the same for a related object, for example ``groups__search=east``.
-  A fact: ``ansible_facts__<path>=<value>``. Use ``__`` between the keys of the fact, and ``[]`` after a key whose value is a list.

Examples:

.. code-block:: none

  name=localhost
  name__icontains=RedHat
  groups__name=east
  ansible_facts__ansible_processor_vcpus=8
  ansible_facts__ansible_processor[]="GenuineIntel"
  ansible_facts__ansible_lo__ipv6[]__scope="host"
  ansible_facts__packages__dnsmasq[]__version="2.66"
  (name=localhost or name=database) and (groups__name=east or groups__name="west coast")

In the ``dnsmasq`` example, the quotes around ``2.66`` make it a text value. Without them it would be read as a number.

Fact search needs cached facts, so jobs must run with fact storage enabled first (see :ref:`ug_inventories_facts`). Besides equality, Belfry supports operators on facts, such as ``__in``, ``__startswith``, ``__icontains``, ``__gt`` and ``__vgte`` for versions, for example ``ansible_facts__ansible_distribution_version__vgte=9.2``. These are described in :ref:`api_fact_search`. Other Django lookups are not supported on facts.

.. _ug_host_filter_facts:

Filter by facts in the web UI
-----------------------------

.. index::
   pair: hosts; fact search

To add a fact condition to a smart host filter or to a list of hosts, use the fact filter dialog:

-  In the form of a smart inventory, click **Add fact condition** next to the **Smart host filter** field.
-  On the **Hosts** page (under **Infrastructure**) and on the **Hosts** tab of an inventory, click **Filter by facts**.

The **Filter hosts by facts** dialog asks for:

-  **Fact**: The path of the fact in the cached facts of the host. Separate nested keys with a dot or with two underscores, for example ``ansible_python.version.major``. A number selects an item of a list. The ``ansible_facts`` prefix is optional.
-  **Operator**: equals, equals (ignore case), contains (ignore case), starts with, ends with (and their ignore-case variants), is one of (comma-separated), number comparisons (``>``, ``>=``, ``<``, ``<=``), version comparisons (the same operators, comparing dot-separated version numbers), is missing or null, or exists.
-  **Value**: The value to compare with. The dialog shows the filter it builds.

Click **Apply**. On a list of hosts, the condition is added to the **Host filter** search. In the smart inventory form, it is appended to the filter field with ``and``. You can also type a filter by hand in the **Host filter** search of the host list, for example ``ansible_facts__ansible_distribution=RedHat``. On the **Hosts** page, the **Smart inventory** button creates a smart inventory from the current search.

For the API and the full list of operators, see :ref:`api_fact_search`.

.. _ug_inventories_constructed:

Constructed inventories
=======================

.. index::
   pair: inventories; constructed

A constructed inventory is a new inventory built from a list of input inventories. It contains copies of the hosts and groups of its input inventories, so jobs can target groups of servers across several inventories. You can add groups and host variables to the content, and filter the hosts to limit its size. It uses the `constructed inventory plugin of Ansible <https://docs.ansible.com/ansible/latest/collections/ansible/builtin/constructed_inventory.html>`_.

Compared to a smart inventory:

-  The normal Ansible host variable namespace is available in the expressions.
-  A constructed inventory provides groups.

A smart inventory takes a ``host_filter`` and selects hosts from the inventories of its organization. A constructed inventory takes ``source_vars`` and ``limit`` and transforms its ``input_inventories`` into a new inventory, complete with groups. Groups (existing or constructed) can then be used in the ``limit`` to reduce the hosts.

Hosts that are disabled in the input inventories are not included.

The content is created by an inventory update that runs ``ansible-inventory``. It always runs before a job that uses the inventory (update on launch). You can set a cache timeout in case the update takes long. A constructed inventory always has exactly one inventory source, which Belfry creates for you. The fields ``source_vars`` and ``limit`` are the fields of that source.

To create one, follow :ref:`ug_inventories_add`. The examples below show the **Source variables** and the **Limit** that you enter.

Group name and variables filtering
----------------------------------

Take two conditions on the hosts of an input inventory:

-  The host variable ``state`` is ``shutdown``.
-  The host is a member of a group with the variable ``account_alias`` set to ``product_dev``.

The variable ``account_alias`` is a group variable. In this example, each account has its own group, with variables that describe the account. This is common in cloud inventories. Group variables are part of the normal host variable namespace in Ansible, so they need no special treatment in the source variables.

The input inventory is an ini file with four hosts, which fit one condition, the other, both or neither:

.. code-block:: ini

  [account_1234]
  host1
  host2 state=shutdown

  [account_4321]
  host3
  host4 state=shutdown

  [account_1234:vars]
  account_alias=product_dev

  [account_4321:vars]
  account_alias=sustaining

The goal is to return only the shutdown hosts in the group whose ``account_alias`` is ``product_dev``, which is ``host2``. There are two ways. The first is recommended.

1. Construct two groups and limit to the intersection.

   Source variables:

   .. code-block:: yaml

     plugin: constructed
     strict: true
     groups:
       is_shutdown: state | default("running") == "shutdown"
       product_dev: account_alias == "product_dev"

   Limit: ``is_shutdown:&product_dev``

   This creates a group for each condition. The limit is a host pattern that returns only the hosts in both groups. See `host patterns in Ansible <https://docs.ansible.com/ansible/latest/inventory_guide/intro_patterns.html>`_. When a variable may be undefined on some hosts, give a default, like ``| default("running")``.

2. Construct one group and limit to that group.

   Source variables:

   .. code-block:: yaml

     plugin: constructed
     strict: true
     groups:
       shutdown_in_product_dev: state | default("running") == "shutdown" and account_alias == "product_dev"

   Limit: ``shutdown_in_product_dev``

   This creates one group with the hosts that fit both conditions. The limit is the group name and returns ``host2``.

.. _constr_inv_debugging:

Debugging tips
^^^^^^^^^^^^^^

Set ``strict`` to ``true``. If a template fails to render, the inventory update of the constructed inventory then fails with an error. Increase the **Verbosity** of the inventory to get more details.

Giving a default, like ``| default("running")``, avoids template errors when ``strict`` is ``true``. You could also set ``strict: false``. A template that fails then leaves the host out of that group, but this makes problems harder to find when the templates grow.

If a group stays empty although it should not, use ``compose`` to expose the intermediate values, and run with an empty ``limit``. An empty limit returns all hosts, so you can inspect the variables of specific hosts:

.. code-block:: yaml

  plugin: constructed
  strict: true
  groups:
    shutdown_in_product_dev: state | default("running") == "shutdown" and account_alias == "product_dev"
  compose:
    resolved_state: state | default("running")
    is_in_product_dev: account_alias == "product_dev"

Nested groups
-------------

Group variables and group membership are inherited. In this inventory, ``host1`` is in ``groupB``, which is a child of ``groupA``, so it is indirectly a member of ``groupA`` and sees its variable:

.. code-block:: yaml

  all:
    children:
      groupA:
        vars:
          filter_var: filter_val
        children:
          groupB:
            hosts:
              host1: {}
      ungrouped:
        hosts:
          host2: {}

To filter on the name of a nested group, use the source variables ``plugin: constructed`` with the limit ``groupA``. This returns ``host1``.

To filter on a group variable, even if the host is only an indirect member:

.. code-block:: yaml

  plugin: constructed
  strict: true
  groups:
    filter_var_is_filter_val: filter_var | default("") == "filter_val"

With the limit ``filter_var_is_filter_val``, ``host1`` is returned. ``host2`` does not have the variable. Because of the default, the expression is false for it instead of producing an error.

Ansible facts
-------------

To filter on facts, jobs must have gathered them first: run a playbook with ``gather_facts: true`` against the inventory with fact storage enabled (see :ref:`ug_inventories_facts`). The facts differ from system to system. These are two examples.

Filter on environment variables:

.. code-block:: yaml

  plugin: constructed
  strict: true
  groups:
    hosts_using_xterm: ansible_env.TERM == "xterm"

Limit: ``hosts_using_xterm``.

Filter on the processor type:

.. code-block:: yaml

  plugin: constructed
  strict: true
  groups:
    intel_hosts: "GenuineIntel" in ansible_processor

Limit: ``intel_hosts``.

.. _ug_inventories_add:

Add a new inventory
===================

.. index::
   pair: inventories; add new
   pair: smart inventories; add new
   pair: constructed inventories; add new

To create an inventory:

1. On the **Inventories** page, click **Create inventory**, and choose **Create inventory**, **Create smart inventory** or **Create constructed inventory**.

2. Fill in the fields:

   -  **Name** (required).
   -  **Description**.
   -  **Organization** (required).
   -  **Smart host filter** (smart inventories only, required): See :ref:`ug_host_filters`.
   -  **Instance groups**: The instance groups the jobs of this inventory run on. You can select several and put them in the order you want.
   -  **Input inventories** (constructed inventories only): The standard inventories to take hosts and groups from. Empty groups of the input inventories are copied too.
   -  **Cache timeout (seconds)** (constructed inventories only): How long an earlier update of the constructed inventory is considered current.
   -  **Verbosity** (constructed inventories only): The level of output of the inventory update, from 0 (Normal) to 5 (WinRM Debug).
   -  **Limit** (constructed inventories only): A host pattern that restricts the hosts of the constructed inventory, for example a group name.
   -  **Labels** (standard inventories only): Labels that describe the inventory, to group and filter inventories and jobs.
   -  **Variables** (**Source variables** for constructed inventories, where it is required and must contain the ``plugin`` parameter): Variables for all hosts of the inventory, in YAML or JSON. For a constructed inventory, they define the groups under the ``groups`` key. Belfry renders each expression for every host, and the host joins the group if the result is true. See the examples in :ref:`ug_inventories_constructed`.
   -  **Prevent instance group fallback** (standard inventories only): Only run jobs on the instance groups listed in this form, instead of falling back to other instance groups.

3. Click **Create inventory**.

After saving, you can configure permissions, groups, hosts and sources, as far as they apply to the kind of inventory.

.. _ug_inventories_add_permissions:

Permissions
-----------

Use the **User Access** and **Team Access** tabs of an inventory to see who has a role on it and to give roles to users and teams. See :ref:`rbac-ug` for the roles.

.. _ug_inventories_add_groups:

Groups
------

.. index::
   single: inventories; groups

Groups are only available in standard inventories. They contain hosts and other groups. On the **Groups** tab of an inventory you can create groups, create hosts and run commands (see :ref:`ug_inventories_run_ad_hoc`).

.. note::

   Inventory sources are not associated with groups. The groups made by a source are top-level groups. They can have child groups, and all of them can have hosts.

To create a group, click **Create group** on the **Groups** tab and fill in:

-  **Name** (required).
-  **Description**.
-  **Variables**: Variables applied to all hosts of this group, in YAML or JSON.

Click **Create group**.

To add groups within a group, open the group and use its **Related Groups** tab. There you can create a new group or add existing ones. Click the name of a group in the list to configure its own related groups and hosts.

The **Groups** tab lists all groups. You can filter it to show only the root groups, which are groups that are not a member of another group.

When you delete a group that has child groups or hosts, a dialog asks what to do: **Delete all groups and hosts**, or **Promote child groups and hosts**, which makes them top-level groups of the inventory.

.. _ug_inventories_add_host:

Hosts
-----

.. index::
   single: inventories; hosts

Hosts can be created on the **Hosts** tab of an inventory, on the **Hosts** tab of a group, or on the **Hosts** page under **Infrastructure**. To create a host, click **Create host** and fill in:

-  **Name** (required).
-  **Description**.
-  **Inventory** (only on the **Hosts** page): The inventory the host belongs to.
-  **Variables**: Host variables in YAML or JSON.

Click **Create host**. In the list of hosts, the **Enabled** switch of a host tells whether Belfry includes the host in job runs. On the **Hosts** tab of a group you can also add existing hosts to the group and disassociate hosts from it.

To configure the groups of a host, open the host and use its **Groups** tab. The **Jobs** tab of a host lists the jobs that ran against it.

Smart and constructed inventories show the hosts they select, but you cannot edit them there.

.. note::

  You can create hosts in bulk with ``/api/v2/bulk/host_create/``. It accepts JSON with the target inventory and a list of hosts. The host names must be unique in the inventory. Either all hosts are added, or an error tells why the operation failed. Use an ``OPTIONS`` request to get the schema.

.. _ug_host_overview:

Host overview
-------------

.. index::
   single: hosts; overview

The **Overview** tab of a host shows the most important information in one place:

-  **Variables** of the host.
-  **Groups**: The groups the host is a direct member of, and all groups including parent groups. Use the **Direct** and **All** toggle to switch.
-  **Facts**: The cached facts of the host and when they were last updated. Use **Search facts** to find a fact. If no facts are shown, run a job with fact storage enabled.
-  **Last result per job template**: For each job template that ran on the host, the result of its last job on this host (OK or Failed) and when it finished.
-  **Recent jobs**: The most recent jobs and ad hoc commands that ran on the host, with their status.

You can open the overview from the **Hosts** page and from the **Hosts** tab of an inventory. For the same data in the API, see :ref:`api_host_overview`.

.. _ug_inventories_facts:

Facts and fact caching
----------------------

.. index::
   single: facts
   single: fact caching

The facts that Ansible gathers about a host are stored per host when a job runs with fact storage enabled (for a job template, the option **Enable fact storage**; for a playbook run directly from a project, see :ref:`ug_projects_launch_playbook`). New facts are merged with the stored ones. The stored facts of a host are shown on the **Facts** tab of the host, and can be used to search hosts (see :ref:`ug_host_filters`) and to build constructed inventories.

When a job with fact storage starts, Belfry writes the stored facts of all hosts in its inventory as files and configures Ansible to use the ``jsonfile`` fact cache plugin. This also lets a job that uses a limit read the facts of all other hosts of the inventory. When the job finishes, Belfry saves the facts that changed. On later runs, only facts that are newer than the **Per-Host Ansible Fact Cache Timeout** (Settings, **Job**, in seconds, ``0`` means no timeout) are used.

New and changed facts are also sent to the logging system, to the ``system_tracking`` logger, with ``host_name``, ``inventory_id`` and ``ansible_facts``. For more details about fact caching and clearing facts, see :ref:`ug_fact_caching`.

.. _ug_inventories_add_source:

Sources
-------

.. index::
   single: inventories; sources

Sources are only available for standard inventories. A source imports hosts and groups from outside, and keeps them up to date. To add a source:

1. Open the inventory and click the **Sources** tab.

2. Click **Create source** and fill in:

   -  **Name** (required).
   -  **Description**.
   -  **Execution environment**: The execution environment that runs the inventory update.
   -  **Source** (required): The kind of source. See :ref:`inventory sources <ug_inventory_sources>`.

3. Fill in the **Source details** (the fields depend on the source, see below). These fields exist for every source:

   -  **Credential**.
   -  **Verbosity** (required): 0 (Warning), 1 (Info) or 2 (Debug). The default is 1.
   -  **Host filter**: A regular expression. Only matching host names are imported. It is applied after the filters of the inventory plugin.
   -  **Enabled variable**: Take the enabled state of the host from this host variable. Use dot notation for nested values, for example ``foo.bar``.
   -  **Enabled value**: The value of the enabled variable that makes the host enabled on import. It is ignored unless an enabled variable is set. If the variable is not found, the host is enabled.
   -  **Source variables**: Variables for the inventory plugin, in YAML or JSON.

   For example, with ``status.power_state`` as enabled variable and ``powered_on`` as enabled value, a host with these variables is enabled:

   .. code-block:: json

      {
        "status": {"power_state": "powered_on", "healthy": true},
        "name": "foobar"
      }

   If ``power_state`` had another value, the host would be disabled on import.

4. Choose the update options below, then click **Create source**.

.. _ug_add_inv_common_fields:

Update options
^^^^^^^^^^^^^^

.. index::
   single: inventory sources; update options

-  **Overwrite**: If selected, hosts and groups that were imported earlier but are no longer in the external source are removed from the inventory. Hosts and groups that were not managed by the source are promoted to the next manually created group. If there is none, they stay in the ``all`` group. If not selected, local hosts and groups that are not in the external source are left alone.
-  **Overwrite variables**: If selected, all variables of child groups and hosts are removed and replaced by those of the external source. If not selected, the local variables are merged with those of the external source.
-  **Update on launch**: Before each job that uses the inventory, Belfry refreshes the inventory from this source. When you select this, **Cache timeout (seconds)** is required. It is the time during which an earlier update counts as current. Jobs that start within that time do not start a new update. This avoids a pile of updates when jobs start faster than the inventory can sync. ``0`` means every job triggers an update.

Update on launch is a dependency system for projects and inventories. It does not prevent two jobs from running at the same time. If a cache timeout is set, a second job uses the inventory update that the first job started, and both wait for it. They can then run at the same time when there is capacity.

If a source uses a project that has **Update revision on launch** selected, the project can be updated first, according to its own cache timeout, before the inventory update starts.

After you save a source, it shows the tabs **Details**, **Schedules** and **Notifications**. Use **Schedules** to sync the source regularly (see :ref:`ug_scheduling`) and **Notifications** to turn notifiers on or off for the source (see :ref:`ug_notifications_on_off`).

The **Sources** tab of the inventory lists the sources. Use **Launch inventory update** to sync one source, or select several and use **Launch inventory updates**. A running update can be canceled with **Cancel inventory update**. You can also edit and delete sources there. The output of each inventory update is part of the jobs list.

.. _ug_inventory_sources:

Inventory sources
^^^^^^^^^^^^^^^^^

The **Source** list contains the inventory plugins that are installed with Belfry, plus **Sourced from a Project**. Most cloud sources need a credential of a matching credential type, and Belfry does not include credential types for them (see :ref:`ug_credentials`). The following sources can be set up with the credential types that Belfry includes.

Sourced from a Project
~~~~~~~~~~~~~~~~~~~~~~

.. index::
   pair: inventories; project-sourced

A source of this kind reads the inventory from the files of a project, which can be a flat inventory file, a directory or an inventory script. Fill in:

-  **Credential**: Optional.
-  **Project** (required).
-  **Inventory file** (required): Select a file or directory of the project from the list. If it is not in the list, type its path, relative to the root of the project.
-  The common fields above.

When Belfry updates the inventory, it runs ``ansible-inventory`` on that path and reads the result. Any inventory format that Ansible supports can be used.

You need the *use* role on the project, because inventory sources can run scripts. To update the project, you need the *update* role on it, also when the update is done indirectly.

.. note::

  If a script in source control runs as inventory, set its execution bit (``chmod +x``) in the repository. Otherwise the update fails with ``[Errno 13] Permission denied``.

Since content from source control can run scripts, you may want to restrict where inventory updates run. An inventory update that is triggered by a project update runs on the same instance as that project update. You can restrict this with the instance groups of the organization of the project. Other inventory updates use the instance groups of their inventory.

Ansible Automation Platform
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Imports an inventory from another automation platform instance. The **Credential** is required and must be of type **Red Hat Ansible Automation Platform**. Use the **Source variables** to select the inventory, as described for the ``awx.awx.tower`` inventory plugin. The other fields are the common fields above.

OpenShift Virtualization
~~~~~~~~~~~~~~~~~~~~~~~~

Imports virtual machines of an OpenShift cluster. The **Credential** must be of type **OpenShift or Kubernetes API Bearer Token**. The other fields are the common fields above.

Amazon EC2
~~~~~~~~~~

The credential is optional for this source, because an instance profile of the host can supply AWS access. Belfry does not include the AWS credential type, so you cannot select an AWS credential.

.. _ug_inventories_view_completed_jobs:

Jobs of an inventory
--------------------

The **Jobs** tab of an inventory lists the jobs that used it. The **Job Templates** tab lists the job templates that use it.

.. _ug_inventories_run_ad_hoc:

Running ad hoc commands
=======================

.. index::
   pair: inventories; ad hoc commands
   single: ad hoc commands

An ad hoc command runs a single Ansible module against hosts, without a playbook. You need the *ad hoc* role on the inventory.

To run one:

1. Open an inventory and go to its **Hosts** or **Groups** tab. Select one or more hosts or groups. You can also use the **Hosts** tab of a group.

2. Click **Run command**.

3. In the wizard, fill in the **Details** step:

   -  **Module** (required): One of ``command``, ``shell``, ``yum``, ``apt``, ``apt_key``, ``apt_repository``, ``apt_rpm``, ``service``, ``group``, ``user``, ``mount``, ``ping``, ``selinux``, ``setup``, ``win_ping``, ``win_service``, ``win_updates``, ``win_group`` or ``win_user``.
   -  **Arguments**: The arguments of the module. Required for ``command`` and ``shell``.
   -  **Verbosity**: 0 (Normal) to 5 (WinRM Debug).
   -  **Limit**: The host pattern that selects hosts in the inventory. It is filled in from your selection. ``all``, ``*`` or an empty value target all hosts.
   -  **Forks**: The number of parallel processes. Empty or less than 1 uses the Ansible default.
   -  **Show changes**: Show the changes that Ansible makes, like ``--diff``.
   -  **Privilege escalation**: Run with administrator privileges, like ``--become``.
   -  **Extra variables**: In YAML or JSON.

4. Click **Next**, and select the **Execution environment**.

5. Click **Next**, and select the **Credential**. It must be a Machine credential with the login information for the remote hosts.

6. Click **Next** to review, then launch the command.

The result is shown in the output of the command, which also appears in the jobs list. Ad hoc commands that ran on a host are listed in its overview (see :ref:`ug_host_overview`).
