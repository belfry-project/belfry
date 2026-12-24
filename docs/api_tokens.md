# API tokens

An API token lets a script call the API without a password. Send it in a header:

    Authorization: Bearer <token>

## Create, list and revoke

* `POST /api/v2/tokens/` (or `/api/v2/users/<id>/personal_tokens/`, `/api/v2/users/<id>/tokens/`) creates a token for yourself.
  Fields: `description` and `scope` (`read` or `write`, default `write`). The response contains the token itself in `token`.
  It is shown only once; afterwards the API shows `$encrypted$`. Tokens can only be created for yourself, also by superusers.
* `GET /api/v2/tokens/` lists tokens (your own; superusers and system auditors see all).
* `PATCH /api/v2/tokens/<id>/` changes `description` or `scope`. `DELETE` revokes the token at once.

## Scopes

* `read`: only `GET`, `HEAD` and `OPTIONS`. Every request that could change something is refused with 403. This holds for every endpoint
  (also launching jobs) and for the websocket. `user_capabilities` in responses are all false.
* `write`: everything the user may do (includes `read`).

Tokens that carry no `read` or `write` scope can not be used for the API at all.

## Settings (Settings > Authentication)

* `API_TOKEN_EXPIRE_SECONDS`: lifetime of new tokens, default one year. Tokens imported from AWX 24.6.1 keep their own expiry.
* `ALLOW_OAUTH2_FOR_EXTERNAL_USERS`: default off. Users who log in through an external provider (for example OIDC or LDAP) can then not use tokens
  (checked each time a token is used).

Expired tokens are refused at once and removed by a periodic task after seven days (`awx-manage cleanup_expired_tokens`).

## Service accounts and the audit trail

Nobody can create a token for another user through the API (403, also for superusers). Administrators with shell access can do it:

    awx-manage create_oauth2_token --user svc-account [--scope read|write] [--description "..."]

The token is printed once, to stdout, and not stored in a readable form. `awx-manage revoke_oauth2_tokens [--user NAME]` revokes the tokens
of one user, or of all users.

Creating, changing and revoking a token (through the API or these commands) is recorded in the activity stream (`object1` is
`o_auth2_access_token`; also under `/api/v2/users/<id>/activity_stream/` of the owner): who did it, for which user, the scope, the expiry and
the description, never the token or its hash.

## Moving from AWX 24.6.1

Personal tokens are imported when migrating, with their value, scope, expiry and description. Tokens that belong to an OAuth application are not
imported: applications are not supported, so these tokens stay in the archive table. There is no OAuth server (`/api/o/`, password grant)
and no `/api/v2/applications/`, `/api/v2/users/<id>/authorized_tokens/`.
