Create an inventory
~~~~~~~~~~~~~~~~~~~~~~~~

.. index::
   single: inventory; create new

An inventory is a collection of hosts that jobs run against.
Inventories belong to an organization.
Permissions to use an inventory are given to users and teams.

#. Open **Infrastructure** and click **Inventories**.
#. Click **Create inventory** and choose **Create inventory**.
#. In **Name**, enter ``Quickstart inventory``.
#. Select the **Organization** ``Quickstart``.
#. Click **Create inventory**.

Now add a host to the inventory.

#. On the inventory page, open the **Hosts** tab.
#. Click **Create host**.
#. In **Name**, enter ``localhost``.
#. In **Variables**, enter the following to make Ansible run on the Belfry server itself:

   .. code-block:: yaml

      ansible_connection: local

#. Click **Create host**.

Inventories can also have groups and sources that import hosts from other systems.
See :ref:`ug_inventories`.
