.. _ug_webhooks:

Working with webhooks
=====================

.. index::
   single: webhooks
   pair: webhooks; GitHub
   pair: webhooks; GitLab
   pair: webhooks; Bitbucket Data Center
   pair: webhooks; payload

A webhook lets another system call Belfry over HTTP when something happens. Belfry can receive webhooks from GitHub, GitLab and Bitbucket Data Center. A webhook event starts a job template or a workflow job template, so you can run automation when someone pushes a commit or opens a pull request.

This page describes the receiving side: how to enable webhooks on a template and how to set up the service. To send messages *from* Belfry to another system, see :ref:`ug_notifications`.

.. contents::
   :local:

.. note::

   Belfry can also post the status of the job (pending, running, success, failure) back to the service. This needs a webhook credential of the type GitHub personal access token, GitLab personal access token or Bitbucket Data Center token. Belfry does not include these credential types, and a custom credential type cannot replace them. Posting the status back is therefore not available. Leave the **Webhook credential** field empty.

.. _ug_webhooks_enable:

Enable webhooks on a template
-----------------------------

To enable webhooks on a job template or a workflow job template:

1. Open the create or edit form of the template. See :ref:`job template webhooks <ug_jt_enable_webhooks>` and :ref:`workflow webhooks <ug_wfjt_enable_webhooks>`.

2. Turn on **Enable webhook**. The section **Webhook details** appears.

3. In **Webhook service**, select **GitHub**, **GitLab** or **Bitbucket Data Center**.

4. Click **Save**. Belfry generates the webhook key and the webhook URL when you save.

5. Open the edit form again. The section **Webhook details** now shows these fields:

   - **Webhook URL**: the address the service must send events to. It has the form ``https://<belfry-host>/api/v2/job_templates/<id>/<service>/``, where ``<service>`` is ``github``, ``gitlab`` or ``bitbucket_dc``. For a workflow job template it starts with ``/api/v2/workflow_job_templates/``.
   - **Webhook key**: a secret that the service uses to sign its requests. Belfry accepts a request only if it carries the correct signature or token. Click the button next to the key (**Update webhook key**) to generate a new key. Then enter the new key in the service. Changing the **Webhook service** also generates a new key.

You can read and rotate the key with the API, too, at ``/api/v2/job_templates/<id>/webhook_key/`` (GET to read, POST to rotate), and the same path under ``workflow_job_templates``.

A webhook event starts the job with the saved values of the template. It cannot answer prompts, so the template must be able to run without them.

How Belfry handles an event
---------------------------

When Belfry receives an event on the webhook URL:

- It checks the secret. For GitHub and Bitbucket Data Center this is an HMAC signature of the request body in the ``X-Hub-Signature`` header. GitHub must use SHA-1. Bitbucket Data Center may use SHA-1 or SHA-256. For GitLab it is the secret token in the ``X-Gitlab-Token`` header. If the check fails, Belfry answers with HTTP status 403 and starts nothing.
- It starts a job with the launch type ``webhook`` and answers with HTTP status 202 and the message ``Job queued.``.
- It ignores an event it already acted on. The same delivery sent a second time gets HTTP status 202 and the message ``Webhook previously received, aborting.``. Belfry identifies a delivery by the ``X-GitHub-Delivery`` header or the ``X-Request-ID`` header (Bitbucket Data Center). GitLab does not send an ID, so Belfry uses a hash of the request body.
- For Bitbucket Data Center, Belfry starts jobs only for the events ``repo:refs_changed``, ``mirror:repo_synchronized``, ``pr:opened``, ``pr:from_ref_updated`` and ``pr:modified``. It answers any other event with HTTP status 200 and ``Webhook ignored``. GitHub and GitLab events of every type start a job. This includes the ``ping`` event that GitHub sends when you create a webhook.

GitHub webhook setup
--------------------

1. Enable webhooks on the template as described above, with **GitHub** as the service.

2. In your GitHub repository, open **Settings** and then **Webhooks**, and click **Add webhook**.

3. Fill in the form:

   - **Payload URL**: paste the **Webhook URL** of the template.
   - **Content type**: select ``application/json``.
   - **Secret**: paste the **Webhook key** of the template.
   - **SSL verification**: leave it enabled. The certificate of Belfry must be trusted by GitHub.

4. Select the events that must start the job. Any selected event starts the template.

5. Leave **Active** selected and click **Add webhook**.

GitHub lists every delivery on the page of the webhook, with the response of Belfry. Use it to see why a delivery failed. For more about GitHub webhooks, see the `GitHub webhooks documentation <https://docs.github.com/en/webhooks>`_.

GitLab webhook setup
--------------------

1. Enable webhooks on the template as described above, with **GitLab** as the service.

2. In your GitLab project, open **Settings** and then **Webhooks**, and click **Add new webhook**.

3. Fill in the form:

   - **URL**: paste the **Webhook URL** of the template.
   - **Secret token**: paste the **Webhook key** of the template.
   - **Trigger**: select the events that must start the job.
   - **Enable SSL verification**: leave it enabled.

4. Click **Add webhook**. You can use the test function of GitLab to send a test event.

For more, see the `GitLab webhooks documentation <https://docs.gitlab.com/user/project/integrations/webhooks/>`_.

Bitbucket Data Center webhook setup
-----------------------------------

1. Enable webhooks on the template as described above, with **Bitbucket Data Center** as the service.

2. In your Bitbucket Data Center repository, open the repository settings, go to **Webhooks**, and create a webhook.

3. Fill in the form:

   - **URL**: paste the **Webhook URL** of the template.
   - **Secret**: paste the **Webhook key** of the template.
   - **Events**: select events from this list: repository push (``repo:refs_changed``), mirror synchronized (``mirror:repo_synchronized``), pull request opened (``pr:opened``), pull request source branch updated (``pr:from_ref_updated``) and pull request modified (``pr:modified``). Belfry ignores other events.

4. Save the webhook.

Names of the menus and fields in Bitbucket Data Center can differ between versions.

.. _ug_webhooks_payload:

Payload output
--------------

Belfry passes the event to the job as extra variables. The job gets these variables, each in a version with the prefix ``awx_`` and one with the prefix ``tower_``:

- ``awx_webhook_event_type``: the type of the event, for example ``push`` or ``pull_request`` on GitHub.
- ``awx_webhook_event_guid``: the ID of the delivery.
- ``awx_webhook_event_ref``: the commit, tag or branch the event refers to. For example, for a GitHub push this is the new commit.
- ``awx_webhook_status_api``: the address that a status could be posted to, if the event has one.
- ``awx_webhook_payload``: the complete body of the request, as a dictionary.

To see the values, open the job and look at **Extra variables** on its details page. In a playbook you can use them like any other variable, for example ``{{ awx_webhook_payload.pull_request.title }}``.

.. note::

   The variables with the prefix ``awx_`` are deprecated. The setting **Include Deprecated AWX Variable Prefix** under **Settings > Job** (``INCLUDE_DEPRECATED_AWX_VAR_PREFIX``) controls whether Belfry still adds them. Use the ``tower_`` variables in new playbooks.
