.. _ug_api_explorer:

API explorer
============

Everything you can do in the web UI you can also do through the Belfry API. Belfry includes an interactive **API explorer** that lists every endpoint of your Belfry server and lets you try requests from the browser.

Open the explorer
-----------------

In the web UI, open the help menu in the top bar and select **API explorer**. It opens ``/api/v2/docs/`` on your Belfry server in a new tab. The same schema is available as ReDoc at ``/api/v2/docs/redoc/``.

Use it
------

Endpoints are grouped by tag. Open an operation to see its parameters, the request body and the possible responses. Select **Try it out** to send a request.

* If you are logged in to the web UI in the same browser, requests use your session.
* Otherwise select **Authorize** and enter your user name and password. The explorer does not keep them after you reload the page.
* Requests have the permissions of your user. What you may not see or change returns an error, as it does in the web UI.

The explorer shows the API of the server you opened it on, so it always matches the version you run.

More about the API
------------------

* :ref:`api_reference` is the reference of the latest Belfry release.
* :ref:`api_browsable_api` is another way to explore: follow links between resources and send requests with forms.
* :ref:`api_launch_playbook`, :ref:`api_host_overview` and :ref:`api_fact_search` describe the API side of features that are also in the web UI.
