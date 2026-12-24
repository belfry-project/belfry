.. _authentication:

Authentication
==============

To authenticate to AWX, include your username and password in each command invocation as shown in the following examples:

.. code:: bash

    CONTROLLER_USERNAME=alice CONTROLLER_PASSWORD=secret awx jobs list
    awx --conf.username alice --conf.password secret jobs list

Alternatively, authenticate with an API token. Create one with ``awx login`` (it asks the API for a token with your username and
password) and pass it with ``--conf.token`` or the ``CONTROLLER_OAUTH_TOKEN`` environment variable:

.. code:: bash

    export CONTROLLER_OAUTH_TOKEN=$(awx login --conf.username alice --conf.password secret -f jq --filter '.token' | tr -d '"')
    awx jobs list

Tokens are sent as ``Authorization: Bearer <token>``. A token has the scope ``read`` or ``write``; a ``read`` token can not change anything.
