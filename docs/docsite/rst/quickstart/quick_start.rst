Before you begin
----------------

.. index::
   single: quick start, intro

In this tutorial you create one of each resource that a job needs:

#. An organization, which owns the other resources.
#. A user in that organization.
#. A credential.
#. A project, which provides the playbook.
#. An inventory with one host, which is the target of the job.
#. A job template, which combines project, inventory and credential.

Then you launch the job template and look at the job and at the **Overview** page.

The playbook in this tutorial runs on the Belfry server itself with a local connection, so it changes nothing on other machines.

.. note::

   Some installations come with demo data, such as a Demo Project, a Demo Inventory and a Demo Job Template.
   This tutorial does not depend on it.
   You create all resources yourself, and you can use names of your own choice.
