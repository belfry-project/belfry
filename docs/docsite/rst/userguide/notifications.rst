.. _ug_notifications:

Notifiers
*********

.. index::
   pair: jobs; notifications
   pair: notifications; inventory sources
   pair: notifications; template
   pair: notifiers; notifications

A notifier tells Belfry where to send a message when a job starts, succeeds, fails, or when a workflow approval needs attention. The API calls a notifier a *notification template*. Each notifier has a name, a description, an organization, a type (Email, Slack, Webhook, and so on) and the settings for that type.

For example:

- An email notifier needs a host, a sender, a recipient list, a port, and optionally a user name and password.
- A Slack notifier needs a token and a list of channels.
- A webhook notifier needs a target URL and optionally HTTP headers.

A *notification* is one message sent by a notifier. For example, when a job fails, Belfry sends a notification using the settings of every notifier that is enabled for the failure of that job.

In short:

- You create a notifier under **Administration > Notifiers**.
- You enable the notifier on the resources you want to watch (organizations, projects, job templates, workflow job templates, inventory sources, or management jobs) and choose when it fires: on start, on success, on failure, or on approval events.
- When a job of that resource changes status, Belfry sends one notification for each matching notifier.

The **Administration > Notifiers** menu entry is shown only to superusers. Through the API, users with the Notification Admin role on an organization can also create and change the notifiers of that organization (see :ref:`rbac-ug`).

.. _ug_notifications_hierarchy:

Which notifiers apply to a job
==============================

.. index::
   pair: notifications; hierarchy

Notifiers that are enabled on a parent resource also apply to the jobs of its children:

- A job template job uses the notifiers enabled on the job template, on its project, and on the organization of the job template.
- A job that runs a playbook of a project directly (without a job template) uses the notifiers of the project and of the organization of the project. See :ref:`api_launch_playbook`.
- A project update uses the notifiers enabled on the project and on the organization of the project.
- An inventory update uses the notifiers enabled on its inventory source and on the organization of its inventory.
- A workflow job uses the notifiers enabled on the workflow job template and on its organization. Approval events use the notifiers enabled for approvals on the workflow job template and on its organization.
- A management job uses only the notifiers enabled on that management job.
- An ad hoc command uses the notifiers enabled on the organizations of the inventories of its hosts.

A notifier that is enabled twice for the same event (for example on the project and on the job template) sends only one notification.

When a job changes status, Belfry creates one notification for each matching notifier and sends it to the destination (email addresses, Slack channels, phone numbers, and so on). The notifications are available through the API as related resources of the job and at ``/api/v2/notifications/``. You can also see the notifications a notifier has sent in the related resources of the notifier.

If a notification fails, the job it belongs to is not affected. You can see the status of a notification at its detail endpoint, ``/api/v2/notifications/<n>/``.

.. _ug_notifications_create:

Create a notifier
=================

.. index::
   pair: notifications; create notifier
   pair: notifier; create

To create a notifier:

1. Click **Administration > Notifiers** in the left navigation bar.

2. Click **Create notifier**.

3. Enter a **Name** (required, up to 150 characters) and, optionally, a **Description**.

4. Select the **Organization** the notifier belongs to (required).

5. Choose a notification type in the **Type** list. The form then shows the **Type details** for that type. See :ref:`ug_notifications_types` for the fields of each type.

6. Optionally, turn on **Customize messages** and change the text of the messages. See :ref:`ug_custom_notifications`.

7. Click **Save notifier**.

On the notifier list, each notifier has the actions **Edit notifier**, **Test notifier**, **Copy notifier** and **Delete notifier**. **Test notifier** sends a test message with the saved settings, and the **Status** column shows the result. You can select several notifiers and click **Delete notifiers** to delete them together.

The details page of a notifier also has the tabs **Team access** and **User access**, where you give teams and users roles on that notifier.

.. note::

   The API also accepts the notification type ``awssns`` (Amazon SNS), but the **Type** list in the UI does not offer it. Use the API to create an Amazon SNS notifier.

.. _ug_notifications_types:

Notification types
==================

.. index::
   pair: notifications; types
   triple: notifications; types; Email
   triple: notifications; types; Grafana
   triple: notifications; types; IRC
   triple: notifications; types; Mattermost
   triple: notifications; types; PagerDuty
   triple: notifications; types; Rocket.Chat
   triple: notifications; types; Slack
   triple: notifications; types; Twilio
   triple: notifications; types; Webhook

Belfry supports these notification types:

.. contents::
   :local:
   :depth: 1

Each type has its own settings and behavior, and you may need to test each one in a different way. Use **Test notifier** to check a notifier after you save it. You can also change the text of each message. See :ref:`ug_custom_notifications`.

Fields that hold a list (recipients, channels, phone numbers, tags) take one entry per line.

Passwords, tokens and keys that you enter are stored encrypted and are shown as ``$encrypted$`` afterward.

Email
-----

The email type supports a wide range of SMTP servers and TLS or SSL connections.

- **Username** and **Password**: optional, for servers that need a login.
- **Host** (required): the SMTP server.
- **Recipient list** (required): one email address per line.
- **Sender email** (required): the address the message comes from.
- **Port** (required): the SMTP port.
- **Timeout** (required): how long, in seconds, Belfry tries to connect to the server before giving up. The allowed range is 1 to 120 seconds. The default in the API is 30.
- **Email options**: select **Use TLS** or **Use SSL** to encrypt the connection.

Grafana
-------

The Grafana type adds an annotation to Grafana. First create an API key in Grafana. This is the key you give to Belfry.

- **Grafana URL** (required): the base URL of the Grafana server, for example ``https://grafana.example.com``. Belfry adds the ``/api/annotations`` path itself.
- **Grafana API key** (required): the API key from Grafana.
- **ID of the dashboard**: the ID of the dashboard to annotate.
- **ID of the panel**: the ID of a panel on that dashboard.
- **Tags for the annotation**: one tag per line, without commas. Use them to tell events apart.
- **Disable SSL verification**: SSL verification is on by default. Select this option to skip the check of the certificate of the target. Use it only when the server has a certificate from an internal or private certificate authority that Belfry does not trust.

IRC
---

The IRC type is a bot that connects to the server, delivers its messages to channels or users, and disconnects. The bot does not support Nickserv identification. If a channel or user does not exist or is offline, the notification does not fail. It fails only when the bot cannot connect.

- **IRC server password**: optional. Leave it empty if the server needs no password.
- **IRC server port** (required).
- **IRC server address** (required): the host name or address of the server.
- **IRC nick** (required): the nickname of the bot.
- **Destination channels or users** (required): one entry per line. You do not need to type the ``#`` for channels or the ``@`` for users.
- The last checkbox is labelled **Disable SSL verification** in the form, but it is stored as the SSL connection setting (``use_ssl``). When selected, the bot connects with SSL.

Mattermost
----------

The Mattermost type posts to a Mattermost incoming webhook.

- **Target URL** (required): the full URL that Belfry posts to.
- **Username**: the user name to show.
- **Channel**: the channel to post to.
- **Icon URL**: the icon to show for the message.
- A checkbox labelled **Verify SSL**. It is stored as ``mattermost_no_verify_ssl``: when it is selected, Belfry does not verify the certificate of the target.

PagerDuty
---------

First create an API key in PagerDuty, then create a service in PagerDuty. The service gives you an integration key.

- **Pagerduty subdomain** (required): the subdomain of your PagerDuty account. If your dashboard is at ``testuser.pagerduty.com``, enter ``testuser``, not the full domain.
- **API token** (required): the API key from PagerDuty.
- **API service/integration key** (required): the integration key of the service.
- **Client identifier** (required): sent with the alert so that PagerDuty can tell which system raised it. This helps when several integrations use the same API key and service.

Rocket.Chat
-----------

- **Target URL** (required): the full URL that Belfry posts to.
- **Username**: the user name to show.
- **Icon URL**: the icon to show for the message.
- **Disable SSL verification**: skips the check of the certificate of the target.

Slack
-----

You need a Slack app with a bot token. See the Slack documentation on creating an app and on bot tokens. Invite the bot to every channel it must post to. Private messages are not supported.

- **Token** (required): the bot token.
- **Destination channels** (required): one Slack channel per line. To answer or start a thread on a specific message, add the ID of the parent message after a comma, for example ``#deploys,1231257890.006423``. The ID has 16 digits, with a dot after the tenth digit.
- **Notification color**: a hex color such as ``#3af`` or ``#789abc``.

Twilio
------

Twilio sends SMS messages. In Twilio, create a phone number to send from, create a messaging service, and add the number to it. You may have to verify the number first. The messaging service needs no status callback URL and does not need to process inbound messages. Twilio uses an account SID (like a user name) and an auth token (like a password) to identify your account.

- **Account SID** (required)
- **Account token** (required)
- **Source phone number** (required): the number of the messaging service, in the form ``+18005550199``.
- **Destination SMS numbers** (required): one number per line, in the form ``+11231231234``.

Webhook
-------

The webhook type sends the notification to a web service as a JSON document with the content type ``application/json``.

- **Username** and **Basic auth password**: optional, to use basic authentication.
- **Target URL** (required): the full URL the notification is sent to.
- **Disable SSL verification**: skips the check of the certificate of the target.
- **HTTP headers**: headers in JSON or YAML form, where keys and values are strings. For example, ``{"Authorization": "Bearer abc123", "MessageType": "Test"}``.
- **HTTP method** (required): **POST** or **PUT**. Use POST unless your web service expects PUT.

The body of the request is the message body of the event. By default it is the job metadata. See :ref:`ug_notifications_webhook_payload`. If the target answers with a redirect (HTTP status 301 or 307), Belfry follows it, up to five attempts. If a redirect goes to another origin, Belfry stops sending the user name, password and custom headers.

.. _ug_notifications_webhook_payload:

Webhook payloads
^^^^^^^^^^^^^^^^

By default, the payload of a job notification is the job metadata. It has these fields:

.. code-block:: none

   id
   name
   url
   created_by
   started
   finished
   status
   traceback
   inventory
   project
   playbook
   credential
   limit
   extra_vars
   hosts

For a ``started`` notification, the payload looks like this:

.. code-block:: json

   {"id": 38, "name": "Demo Job Template", "url": "https://belfry.example.com/jobs/playbook/38",
    "created_by": "alice", "started": "2026-07-28T19:57:07.888193+00:00", "finished": null,
    "status": "running", "traceback": "", "inventory": "Demo Inventory", "project": "Demo Project",
    "playbook": "hello_world.yml", "credential": "Demo Credential", "limit": "",
    "extra_vars": "{}", "hosts": {}}

For a ``success`` or ``error`` notification, the payload also holds the result for each host:

.. code-block:: json

   {"id": 46, "name": "Demo Job Template", "url": "https://belfry.example.com/jobs/playbook/46",
    "created_by": "alice", "started": "2026-07-28T20:43:36.966686+00:00",
    "finished": "2026-07-28T20:43:44.936072+00:00", "status": "failed", "traceback": "",
    "inventory": "Demo Inventory", "project": "Demo Project", "playbook": "fail.yml",
    "credential": null, "limit": "", "extra_vars": "{}",
    "hosts": {"localhost": {"failed": true, "changed": 0, "dark": 0, "failures": 1, "ok": 1,
    "processed": 1, "skipped": 0, "rescued": 0, "ignored": 0}}}

.. _ug_notifications_destinations:

Destinations that are blocked by default
----------------------------------------

.. index::
   pair: notifications; blocked destinations
   pair: notifications; NOTIFICATION_IP_ALLOW_LIST

The Grafana, Mattermost, Rocket.Chat and Webhook types send requests to a URL that you enter. To prevent server-side request forgery, Belfry resolves the host name of that URL before it sends anything. It refuses to send to private, loopback, link-local and reserved addresses. Addresses in the link-local ranges (``169.254.0.0/16`` and ``fe80::/10``) are always refused. If a notification does not arrive because of this, the notification shows an error that names the blocked address.

To allow an internal destination, a superuser adds it to **Notification Connections Allowed List** under **Settings > System**. You can enter:

- an IP address or a CIDR range, for example ``10.50.0.0/24``. Resolved addresses inside the range are then allowed.
- a host name, for example ``elastic.internal.example.com``. The address check is skipped for that host. This trusts DNS for that host, so prefer IP addresses or ranges where you can.
- a host name with a leading dot, for example ``.internal.example.com``, to allow all subdomains.

.. _ug_notifications_timeout:

Notifications that get no answer
--------------------------------

.. index::
   pair: notifications; NOTIFICATION_SEND_TIMEOUT

A notification never holds up a job, a workflow or the processing of events. If the destination does not answer, the notification is marked as failed and shows a short error. The error does not repeat the URL, because the URL of a webhook is often a secret.

A superuser sets how long a notification waits under **Settings > System**, in **Notification Send Timeout** (setting ``NOTIFICATION_SEND_TIMEOUT``, 30 seconds by default). It applies to the Grafana, Mattermost, Rocket.Chat, Webhook, Slack, Twilio, Amazon SNS and IRC types. For the types that send a request to a URL, a redirect counts within the same time, and the connection itself gets at most 10 seconds. The email type has its own **Timeout** field.

.. _ug_custom_notifications:

Customize messages
==================

.. index::
   pair: notifications; custom messages

You can change the text of each message of every notification type. Turn on **Customize messages** at the bottom of the notifier form. Belfry then shows a field for the message and, depending on the type, the message body of each event:

- Start
- Success
- Error
- Workflow approved
- Workflow denied
- Workflow pending (the approval node is waiting for a decision)
- Workflow timed out

The fields are filled with the default text of the notification type. The fields depend on the type:

- Email and PagerDuty have a **Message** (used as the subject) and a **Message body**.
- The other types use only the **Message**.

Messages and message bodies have different content:

- A message is always a single line of text. New lines are not allowed.
- A message body is either a block of text or a dictionary:

  - The default body of the webhook type is ``{{ job_metadata }}``, which is a dictionary. You can keep it or write your own dictionary.
  - The default body of the email type is a block of text:

    .. code-block:: none

       {{ job_friendly_name }} #{{ job.id }} had status {{ job.status }}, view details at {{ url }}

       {{ job_metadata }}

    You can change this text, keep ``{{ job_metadata }}`` or remove it.

Messages are rendered with Jinja, the same template language Ansible uses. Use double curly braces to insert a value, for example ``{{ job.name }}``. Belfry only allows the fields listed in :ref:`ir_notifications_reference`. If a template has a syntax error or uses a field that is not allowed, Belfry shows an error when you save the notifier. If you clear a custom message, Belfry uses the default message again. If a message fails to render when a notification is sent, for example because a job does not have the value the template expects, Belfry writes the error in its log and sends the default message instead. The job and the other notifiers are not affected.

The default message of every type and event, except for approvals, is:

.. code-block:: none

   {{ job_friendly_name }} #{{ job.id }} '{{ job.name }}' {{ job.status }}: {{ url }}

The default messages for approval events look like this (the other approval events use *was approved*, *was denied* and *has timed out*):

.. code-block:: none

   The approval node "{{ approval_node_name }}" needs review. This node can be viewed at: {{ workflow_url }}

The job metadata
----------------

``{{ job_metadata }}`` is rendered as a dictionary that describes the job. For every kind of job it holds these fields:

- ``id``
- ``name``
- ``url``
- ``created_by``
- ``started``
- ``finished``
- ``status``
- ``traceback``

.. note::

   You cannot query a single field of ``{{ job_metadata }}``. If you use it in a message, Belfry inserts all of it.

For a project update, the dictionary looks like this:

.. code-block:: none

   {"id": 18,
    "name": "Project - Space Procedures",
    "url": "https://belfry.example.com/jobs/project/18",
    "created_by": "admin",
    "started": "2026-10-26T00:20:45.139356+00:00",
    "finished": "2026-10-26T00:20:55.769713+00:00",
    "status": "successful",
    "traceback": ""}

For a job that runs a playbook, it also holds these fields:

- ``inventory``
- ``project``
- ``playbook``
- ``credential``
- ``limit``
- ``extra_vars``
- ``hosts``

For a workflow job, it holds the additional field ``body``. It lists all the nodes of the workflow job with the job of each node and its status.

For more about Jinja, see the `Jinja template designer documentation <https://jinja.palletsprojects.com/en/stable/templates/>`_.

On the details page of a notifier, Belfry shows the custom messages only if you changed at least one of them. If you save a notifier without changing the default text, the details page does not list the messages.

.. _ug_notifications_on_off:

Enable and disable notifiers on a resource
==========================================

.. index::
   pair: notifications; enable
   pair: notifications; disable

You choose which notifier is used for which event on the **Notifications** tab of a resource. The tab lists all notifiers. Each row has a switch for **Start**, **Success** and **Failure**. Turn a switch on to send a notification for that event with that notifier. For organizations and workflow job templates there is also an **Approval** switch for approval events.

The **Notifications** tab exists on these resources:

- Organizations
- Projects
- Job templates
- Workflow job templates
- Inventory sources
- Management jobs (under **Administration > Management Jobs**)

If no notifiers exist yet, create one first. See :ref:`ug_notifications_create`.

Some behaviors to keep in mind:

- If a workflow job template and a job template inside that workflow both have a notifier enabled on start, you get a notification for both.
- You can enable notifiers on many job templates inside one workflow.
- If you enable a notifier on a job template that uses job slicing, every slice sends its own notification.

For workflows that have approval nodes, see :ref:`ug_wf_approval_nodes`.

.. _ug_notifications_base_url:

The host name in notifications
==============================

.. index::
   pair: notifications; hostname configuration
   pair: notifications; TOWER_URL_BASE

The links in notifications start with the setting **Base URL of the service**. Change it under **Settings > System**, for example to ``https://belfry.example.com``. A new installation does not normally need this change. If the links in your notifications point to the wrong address, correct this setting.

Notifiers in the API
====================

.. index::
   pair: notifications; API endpoints

Resources that support notifiers have these related endpoints, where ``N`` is the ID of the resource:

.. code-block:: none

   /api/v2/organizations/N/notification_templates_started/
   /api/v2/organizations/N/notification_templates_success/
   /api/v2/organizations/N/notification_templates_error/
   /api/v2/organizations/N/notification_templates_approvals/

The ``notification_templates_started``, ``notification_templates_success`` and ``notification_templates_error`` endpoints support GET and POST on:

- Organizations
- Projects
- Inventory sources
- Job templates
- System job templates (management jobs)
- Workflow job templates

The ``notification_templates_approvals`` endpoint exists for organizations and workflow job templates. To enable a notifier, POST ``{"id": <notifier id>}`` to the endpoint. To disable it, POST ``{"id": <notifier id>, "disassociate": true}``.
