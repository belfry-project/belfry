.. _ug_search:

Search, filter and sort
=======================

.. index::
   single: searching
   single: filtering
   single: sorting

Lists in Belfry have a toolbar above the table.
Use it to find resources and to change their order.

Filter a list
-------------

#. In the toolbar, choose the field to filter on from the drop-down list next to the filter box. The available fields depend on the list. Typical fields are **Name**, **Description**, **Keyword** and **Organization**. Some lists also offer fields such as **Type**, **Created by** and **Modified by**.
#. Enter a value and press Enter, or choose a value from the list. Text filters match names that contain the text, and ignore upper and lower case.
#. Repeat for more fields. Filters on different fields must all match. Several values for the same field show resources that match any of them.

Active filters are shown below the toolbar.
Remove a single filter with its close button, or remove all of them with **Clear all filters**.

The **Keyword** filter searches the name and description of the resources at the same time.

Filter hosts by facts
---------------------

On a list of hosts, the toolbar has a **Filter hosts by facts** action.
It builds a filter on the cached facts of the hosts, for example hosts where a fact equals a value, contains a text, or is higher than a number.
The same dialog is available when you create a smart inventory.
The query syntax of the API is described in :ref:`api_fact_search`.

Sort a list
-----------

Use the sort control of the toolbar to choose the column to sort on and the direction, ascending or descending.
Table columns that can be sorted also react to a click on their header.

Filters and sorting in the API
------------------------------

Every filter and sort of the user interface is a query parameter of the REST API.
To use the same filters in your own tools, see :doc:`../rest_api/filtering`, :doc:`../rest_api/searching` and :doc:`../rest_api/sorting`.
