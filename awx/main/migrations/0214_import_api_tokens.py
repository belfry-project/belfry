import logging
import re

from datetime import timezone as dt_timezone

from django.conf import settings
from django.db import migrations, transaction
from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_naive, make_aware, now

logger = logging.getLogger('awx.main.migrations')

# Written by main migration 0204: the access tokens of the AWX OAuth 2 provider, with the token itself only as sha256 hash
# (the same format ansible_base.oauth2_provider stores: '$sha256$<hex digest>'), so the holder of a token can keep using it.
ARCHIVE_TABLE = 'legacy_auth_oauth2accesstoken'
COLUMNS = ('id', 'user_id', 'application_id', 'scope', 'expires', 'created', 'modified', 'description', 'last_used', 'token_sha256')
HASH_RE = re.compile(r'^\$sha256\$[0-9a-f]{64}$')
BATCH = 500


def _datetime(value):
    if value is None:
        return None
    if isinstance(value, str):  # sqlite returns text for raw queries
        value = parse_datetime(value)
        if value is None:
            return None
    if is_naive(value):
        value = make_aware(value, dt_timezone.utc)
    return value


def _scope(value):
    """Scopes of AWX 24.6.1 are `read` and `write`. Anything else (also an empty scope, which could not change anything there) becomes `read`."""
    words = list(dict.fromkeys(w for w in (value or '').split() if w in ('read', 'write')))
    return ' '.join(words) if words else 'read'


def import_personal_tokens(apps, schema_editor):
    """
    Import the personal access tokens of AWX 24.6.1 from the archive table, so that scripts that use them keep working.

    - Only personal tokens are imported. Tokens that belong to an OAuth application stay in the archive: the applications are not
      carried over, so those tokens could not be revoked with their application (or by the administrators of its organization) any more.
    - Expired tokens, tokens of users that do not exist any more and rows without a valid hash are skipped.
    - Tokens keep their expiry, scope, description, creation date and last use. They are not extended.
    - Safe to run again: tokens that were imported before are skipped. Without archive table nothing happens.
    """
    connection = schema_editor.connection
    if ARCHIVE_TABLE not in connection.introspection.table_names():
        return

    Token = apps.get_model('dab_oauth2_provider', 'OAuth2AccessToken')
    User = apps.get_model(*settings.AUTH_USER_MODEL.split('.'))
    qn = connection.ops.quote_name
    current_time = now()
    counts = dict(imported=0, application_tokens=0, expired=0, missing_user=0, invalid=0, already_there=0)

    with connection.cursor() as cursor:
        cursor.execute(f'SELECT {", ".join(qn(c) for c in COLUMNS)} FROM {qn(ARCHIVE_TABLE)} ORDER BY {qn("id")}')
        rows = cursor.fetchall()

    for start in range(0, len(rows), BATCH):
        batch = [dict(zip(COLUMNS, row)) for row in rows[start : start + BATCH]]
        user_ids = set(User.objects.filter(pk__in={r['user_id'] for r in batch if r['user_id'] is not None}).values_list('pk', flat=True))
        existing = set(Token.objects.filter(token__in=[r['token_sha256'] for r in batch if r['token_sha256']]).values_list('token', flat=True))
        to_create = []
        for row in batch:
            expires = _datetime(row['expires'])
            if row['application_id'] is not None:
                counts['application_tokens'] += 1
            elif not row['token_sha256'] or not HASH_RE.match(row['token_sha256']):
                counts['invalid'] += 1
            elif expires is None or expires <= current_time:
                counts['expired'] += 1
            elif row['user_id'] not in user_ids:
                counts['missing_user'] += 1
            elif row['token_sha256'] in existing:
                counts['already_there'] += 1
            else:
                created = _datetime(row['created']) or current_time
                modified = _datetime(row['modified']) or created
                to_create.append(
                    (
                        Token(
                            token=row['token_sha256'],
                            user_id=row['user_id'],
                            scope=_scope(row['scope']),
                            expires=expires,
                            description=row['description'] or '',
                            last_used=_datetime(row['last_used']),
                            created=created,
                            modified=modified,
                        ),
                        created,
                        modified,
                    )
                )
                existing.add(row['token_sha256'])
                counts['imported'] += 1
        # bulk_create does not call save(): the value in token_sha256 is already the hash and must not be hashed again
        with transaction.atomic():
            Token.objects.bulk_create([t for t, _c, _m in to_create])
            for token, created, modified in to_create:
                # created is set automatically on insert: restore the original dates
                Token.objects.filter(token=token.token).update(created=created, modified=modified)

    logger.info(
        'API tokens imported from the archive of the AWX OAuth 2 tokens: %(imported)d imported, %(already_there)d already there, %(expired)d expired, '
        '%(missing_user)d of users that do not exist, %(invalid)d without a valid hash, %(application_tokens)d belonging to an OAuth application (left in the archive)',
        counts,
    )


class Migration(migrations.Migration):
    dependencies = [
        ('main', '0213_convert_system_auditor_definition'),
        ('dab_oauth2_provider', '0010_oauth2application_pkce_required'),
    ]

    operations = [
        migrations.RunPython(import_personal_tokens, migrations.RunPython.noop),
    ]
