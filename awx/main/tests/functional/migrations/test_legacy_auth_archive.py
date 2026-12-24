import pytest
from cryptography.fernet import InvalidToken
from django.conf import settings
from django.db import connection
from django.test.utils import override_settings
from django.utils.timezone import now

from awx.api.versioning import reverse
from awx.conf.models import Setting
from awx.main.utils.encryption import decrypt_field, encrypt_field

PREFIX = '$encrypted$UTF8$AESCBC$'
LATEST_CONF = ('conf', '0016_remove_tacacs_plus_auth_conf')


def _create(model, key, value, encrypt=False, user=None):
    row = model.objects.create(key=key, value=value if not encrypt else '', user=user, created=now(), modified=now())
    if encrypt:
        row.value = encrypt_field(type('R', (), {'pk': row.pk, 'value': value})(), 'value')
        row.save(update_fields=['value'])
    return row


@pytest.mark.django_db
class TestConfMigrations:
    def test_auth_settings_are_renamed_not_deleted(self, migrator):
        old_state = migrator.apply_initial_migration(('conf', '0010_change_to_JSONField'))
        Old = old_state.apps.get_model('conf', 'Setting')
        User = old_state.apps.get_model('auth', 'User')
        user = User.objects.create(username='someone')
        keys = {
            'AUTH_LDAP_SERVER_URI': 'ldaps://ldap.example.com',  # 0011
            'AUTH_LDAP_5_TEAM_MAP': {'t': {'users': True}},  # 0011
            'SOCIAL_AUTH_OIDC_KEY': 'client-id',  # 0012
            'RADIUS_SERVER': 'radius.example.com',  # 0013
            'SOCIAL_AUTH_SAML_ENABLED_IDPS': {'idp': {}},  # 0014
            'SOCIAL_AUTH_GITHUB_KEY': 'gh',  # 0015
            'TACACSPLUS_HOST': 'tacacs.example.com',  # 0016
        }
        rows = {key: _create(Old, key, value) for key, value in keys.items()}
        secret = _create(Old, 'AUTH_LDAP_BIND_PASSWORD', 'ldap-secret', encrypt=True)
        user_row = _create(Old, 'AUTH_LDAP_USER_SEARCH', 'x', user=user)
        kept = _create(Old, 'AUTHENTICATION_BACKENDS', ['awx.main.backends.AWXModelBackend'])
        assert secret.value.startswith(PREFIX)
        pks = {r.pk: r.key for r in list(rows.values()) + [secret, user_row, kept]}
        encrypted_before = Old.objects.get(pk=secret.pk).value

        new_state = migrator.apply_tested_migration(LATEST_CONF)
        New = new_state.apps.get_model('conf', 'Setting')

        for key, value in keys.items():
            assert not New.objects.filter(key=key).exists()
            row = New.objects.get(key=f'LEGACY_AUTH__{key}')
            assert row.pk == rows[key].pk
            assert row.value == value
        assert New.objects.get(pk=user_row.pk).key == 'LEGACY_AUTH__AUTH_LDAP_USER_SEARCH'
        assert New.objects.get(pk=user_row.pk).user_id == user.pk
        # settings that were never deleted are not touched
        assert New.objects.get(pk=kept.pk).key == 'AUTHENTICATION_BACKENDS'

        # the encrypted value is byte for byte the same and still decrypts under the new key name
        archived = New.objects.get(pk=secret.pk)
        assert archived.key == 'LEGACY_AUTH__AUTH_LDAP_BIND_PASSWORD'
        assert archived.value == encrypted_before
        assert decrypt_field(archived, 'value') == 'ldap-secret'
        assert len(New.objects.all()) == len(pks)

    def test_longest_key_fits(self):
        longest = max(
            len(k) for k in ('SOCIAL_AUTH_GITHUB_ENTERPRISE_TEAM_SECRET', 'SOCIAL_AUTH_GITHUB_ENTERPRISE_ORG_NAME', 'SOCIAL_AUTH_SAML_ORGANIZATION_ATTR')
        )
        assert longest + len('LEGACY_AUTH__') <= Setting._meta.get_field('key').max_length

    def test_reverse_restores_keys(self, migrator):
        migrator.apply_initial_migration(('conf', '0010_change_to_JSONField'))
        new_state = migrator.apply_tested_migration(LATEST_CONF)
        New = new_state.apps.get_model('conf', 'Setting')
        New.objects.create(key='LEGACY_AUTH__RADIUS_SERVER', value='r', created=now(), modified=now())
        old_state = migrator.apply_tested_migration(('conf', '0010_change_to_JSONField'))
        assert old_state.apps.get_model('conf', 'Setting').objects.filter(key='RADIUS_SERVER').count() == 1

    def test_already_migrated_database_is_untouched(self, migrator):
        # A database that ran the old deleting migrations has no auth rows (or some other rows):
        # running the new code over it changes nothing and does not fail.
        old_state = migrator.apply_initial_migration(('conf', '0010_change_to_JSONField'))
        Old = old_state.apps.get_model('conf', 'Setting')
        Old.objects.create(key='AWX_ISOLATION_SHOW_PATHS', value=['/home'], created=now(), modified=now())
        new_state = migrator.apply_tested_migration(LATEST_CONF)
        New = new_state.apps.get_model('conf', 'Setting')
        assert list(New.objects.values_list('key', flat=True)) == ['AWX_ISOLATION_SHOW_PATHS']


@pytest.mark.django_db
class TestArchivedRowsAreInvisible:
    @pytest.fixture
    def archived(self):
        # Setting.save() is used here as in the migration (no registered key, so no encryption on save)
        plain = Setting.objects.create(key='LEGACY_AUTH__AUTH_LDAP_SERVER_URI', value='ldaps://ldap.example.com')
        secret = Setting.objects.create(key='LEGACY_AUTH__AUTH_LDAP_BIND_PASSWORD', value='')
        secret.value = encrypt_field(secret, 'value')
        secret.save()
        return plain, secret

    def test_settings_api_does_not_show_or_remove_them(self, get, delete, admin, archived):
        for slug in ('all', 'authentication', 'system', 'changed'):
            url = reverse('api:setting_singleton_detail', kwargs={'category_slug': slug})
            resp = get(url, user=admin, expect=200)
            assert not [k for k in resp.data if 'LEGACY_AUTH' in k or 'LDAP' in k]
            assert 'ldap-secret' not in str(resp.data)
        delete(reverse('api:setting_singleton_detail', kwargs={'category_slug': 'all'}), user=admin, expect=204)
        assert Setting.objects.filter(key__startswith='LEGACY_AUTH__').count() == 2

    def test_settings_loader_ignores_them(self, archived):
        settings._awx_conf_memoizedcache.clear()
        assert not hasattr(settings, 'LEGACY_AUTH__AUTH_LDAP_SERVER_URI')
        assert 'LEGACY_AUTH__AUTH_LDAP_SERVER_URI' not in dir(settings)
        assert not settings.is_overridden('LEGACY_AUTH__AUTH_LDAP_SERVER_URI')

    def test_regenerate_secret_key_reencrypts_archived_secret(self, archived):
        plain, secret = archived
        secret.value = encrypt_field(type('R', (), {'pk': secret.pk, 'value': 'ldap-secret'})(), 'value')
        secret.save()
        old = Setting.objects.get(pk=secret.pk).value
        from awx.main.management.commands import regenerate_secret_key

        new_key = regenerate_secret_key.Command().handle()
        new = Setting.objects.get(pk=secret.pk)
        assert new.value != old
        assert new.value.startswith(PREFIX)
        with pytest.raises(InvalidToken):
            decrypt_field(new, 'value')
        with override_settings(SECRET_KEY=new_key):
            assert decrypt_field(new, 'value') == 'ldap-secret'
        # the plain archived row is not changed
        assert Setting.objects.get(pk=plain.pk).value == 'ldaps://ldap.example.com'


@pytest.fixture
def no_archive_tables():
    # The migration reverse is a no-op, so archive tables of an earlier test survive in the test database
    with connection.cursor() as cursor:
        for table in ('legacy_auth_profile', 'legacy_auth_userenterpriseauth', 'legacy_auth_oauth2application', 'legacy_auth_oauth2accesstoken'):
            cursor.execute(f'DROP TABLE IF EXISTS {table}')


@pytest.mark.django_db
@pytest.mark.usefixtures('no_archive_tables')
class TestMainArchiveTables:
    def _tables(self):
        return connection.introspection.table_names()

    def test_ldap_dn_and_enterprise_links_are_archived(self, migrator):
        old_state = migrator.apply_initial_migration(('main', '0203_remove_team_of_teams'))
        User = old_state.apps.get_model('auth', 'User')
        Profile = old_state.apps.get_model('main', 'Profile')
        ldap_user = User.objects.create(username='ldap-user')
        plain_user = User.objects.create(username='plain-user')
        Profile.objects.create(user=ldap_user, ldap_dn='uid=ldap-user,dc=example,dc=com', created=now(), modified=now())
        Profile.objects.create(user=plain_user, ldap_dn='', created=now(), modified=now())
        with connection.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE sso_userenterpriseauth (id integer PRIMARY KEY, provider varchar(32) NOT NULL, user_id integer NOT NULL REFERENCES auth_user (id),'
                " created datetime, modified datetime)"
            )
            cursor.execute("INSERT INTO sso_userenterpriseauth (id, provider, user_id) VALUES (1, 'radius', %s)", [plain_user.pk])

        migrator.apply_tested_migration(('main', '0204_squashed_deletions'))

        assert 'main_profile' not in self._tables()
        assert 'sso_userenterpriseauth' not in self._tables()
        with connection.cursor() as cursor:
            cursor.execute('SELECT user_id, ldap_dn FROM legacy_auth_profile')
            assert cursor.fetchall() == [(ldap_user.pk, 'uid=ldap-user,dc=example,dc=com')]
            cursor.execute('SELECT user_id, provider FROM legacy_auth_userenterpriseauth')
            assert cursor.fetchall() == [(plain_user.pk, 'radius')]
        # no foreign keys: users can still be deleted
        assert not connection.introspection.get_relations(connection.cursor(), 'legacy_auth_profile')

    def test_nothing_is_created_when_there_is_nothing_to_keep(self, migrator):
        old_state = migrator.apply_initial_migration(('main', '0203_remove_team_of_teams'))
        User = old_state.apps.get_model('auth', 'User')
        old_state.apps.get_model('main', 'Profile').objects.create(user=User.objects.create(username='u'), ldap_dn='', created=now(), modified=now())
        migrator.apply_tested_migration(('main', '0204_squashed_deletions'))
        assert 'legacy_auth_profile' not in self._tables()
        assert 'legacy_auth_userenterpriseauth' not in self._tables()


@pytest.mark.django_db
@pytest.mark.usefixtures('no_archive_tables')
class TestOAuth2Archive:
    def test_tokens_are_archived_as_hash_only(self, migrator):
        import hashlib

        from ansible_base.lib.utils.hashing import hash_string

        old_state = migrator.apply_initial_migration(('main', '0203_remove_team_of_teams'))
        User = old_state.apps.get_model('auth', 'User')
        App = old_state.apps.get_model('main', 'OAuth2Application')
        Token = old_state.apps.get_model('main', 'OAuth2AccessToken')
        user = User.objects.create(username='token-owner')
        app = App.objects.create(
            name='app',
            user=user,
            client_type='confidential',
            authorization_grant_type='password',
            client_secret=PREFIX + 'abc',
            redirect_uris='',
        )
        token = Token.objects.create(user=user, token='plain-token-value', scope='write', expires=now(), description='d')
        with connection.cursor() as cursor:
            # In databases that came from AWX this column was added by the oauth2_provider app
            cursor.execute('ALTER TABLE main_oauth2accesstoken ADD COLUMN application_id integer')
            cursor.execute('UPDATE main_oauth2accesstoken SET application_id = %s', [app.pk])
        Token.objects.create(user=user, token='second-token', scope='read', expires=now())

        migrator.apply_tested_migration(('main', '0204_squashed_deletions'))

        tables = connection.introspection.table_names()
        assert 'main_oauth2accesstoken' not in tables
        with connection.cursor() as cursor:
            cursor.execute('SELECT * FROM legacy_auth_oauth2accesstoken ORDER BY id')
            columns = [c[0] for c in cursor.description]
            rows = [dict(zip(columns, r)) for r in cursor.fetchall()]
            assert 'token' not in columns
            assert 'plain-token-value' not in str(rows) and 'second-token' not in str(rows)
            first = rows[0]
            assert first['id'] == token.pk and first['user_id'] == user.pk and first['application_id'] == app.pk
            assert first['scope'] == 'write' and first['description'] == 'd'
            assert first['token_sha256'] == hash_string('plain-token-value', hasher=hashlib.sha256, algo='sha256')
            assert rows[1]['token_sha256'] == hash_string('second-token', hasher=hashlib.sha256, algo='sha256')
            cursor.execute('SELECT id, client_id, client_secret, name, user_id FROM legacy_auth_oauth2application')
            assert cursor.fetchall() == [(app.pk, app.client_id, PREFIX + 'abc', 'app', user.pk)]

    def test_no_rows_no_archive_tables(self, migrator):
        migrator.apply_initial_migration(('main', '0203_remove_team_of_teams'))
        migrator.apply_tested_migration(('main', '0204_squashed_deletions'))
        tables = connection.introspection.table_names()
        assert 'legacy_auth_oauth2accesstoken' not in tables
        assert 'legacy_auth_oauth2application' not in tables
