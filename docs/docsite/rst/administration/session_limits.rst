.. _ag_session_limits:

Sessions
========

.. index::
   single: session limits
   pair: SESSIONS_PER_USER; session limits
   pair: AUTH_BASIC_ENABLED; session limits

Users who log in to the UI get a session (a cookie named ``awx_sessionid``). These settings of the ``authentication`` category control the sessions; change them with ``/api/v2/settings/authentication/`` (see :ref:`ag_configure_awx`).

``SESSION_COOKIE_AGE`` (default 1800)
   The time in seconds a session may be idle before the user has to log in again. Every request with a valid session extends it. The minimum is 60.

``SESSIONS_PER_USER`` (default -1)
   The maximum number of simultaneous sessions of one user. ``-1`` is no limit. When a user logs in and has more sessions than allowed, the oldest ones are ended. With ``1`` a user who logs in on a phone is logged out on the laptop. The limit counts sessions per user, not per address.

``AUTH_BASIC_ENABLED`` (default on)
   Whether the API accepts HTTP basic authentication. Basic authentication does not create a session, so it is not counted by the session limit. Because Belfry has no API tokens, scripts, the ``awx`` CLI, the ``awx.awx`` collection and Prometheus authenticate with basic authentication: do not turn it off unless every client can use a session or a JWT from a gateway.

The cookie flags ``SESSION_COOKIE_SECURE`` and ``CSRF_COOKIE_SECURE`` are on by default, so logging in over plain HTTP does not work (see :ref:`ag_troubleshooting`).

To end sessions at once (for example after a user's role changed), use ``awx-manage expire_sessions`` for all users or ``awx-manage expire_sessions --user <username>`` for one user, in a pod of the task or web deployment. Expired sessions are removed from the database by the management job *Cleanup Expired Sessions* (see :ref:`ag_management_jobs`).

If a user keeps having to log in again, clear the cookies of the browser for the site.
