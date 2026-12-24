"""Fills a database with a few objects and tokens. Run with: awx-manage shell < seed.py (in AWX 24.6.1 or Belfry 1.3.3).

Writes /state/seed.json: what verify.py checks later, with the plain tokens of AWX (they are the point of the test).
"""

import json
import os
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils.timezone import now

from awx.conf.models import Setting
from awx.main.models import Credential, CredentialType, Host, Inventory, Organization, Team

try:
    from awx.main.models.oauth import OAuth2AccessToken, OAuth2Application
except ImportError:  # Belfry 1.3.x has no tokens any more
    OAuth2AccessToken = OAuth2Application = None

org = Organization.objects.create(name='Upgrade Org')
team = Team.objects.create(name='Upgrade Team', organization=org)
admin = User.objects.create_superuser('upgrade-admin', 'admin@example.com', 'Admin-pw-123!')
member = User.objects.create_user('upgrade-member', 'member@example.com', 'Member-pw-123!')
team.member_role.members.add(member)
inventory = Inventory.objects.create(name='Upgrade Inventory', organization=org)
for number in range(5):
    Host.objects.create(name=f'host-{number}.example.com', inventory=inventory)
machine = CredentialType.objects.get(kind='ssh', managed=True)
credential = Credential.objects.create(
    name='Upgrade Credential', credential_type=machine, inputs={'username': 'root', 'password': 'the-secret-password'}, organization=org
)

# settings of the login methods that Belfry keeps under LEGACY_AUTH__ (never exposed through the API)
for key, value in (('SOCIAL_AUTH_OIDC_KEY', '"client-id"'), ('SOCIAL_AUTH_OIDC_OIDC_ENDPOINT', '"https://idp.example.com"')):
    Setting.objects.create(key=key, value=value)

tokens = {}
if OAuth2AccessToken is not None:
    soon, long_ago = now() + timedelta(days=300), now() - timedelta(days=3)
    application = OAuth2Application.objects.create(
        name='Upgrade App', user=admin, client_type='confidential', authorization_grant_type='password', organization=org
    )
    tokens = {
        'admin-write': OAuth2AccessToken.objects.create(user=admin, token='upgrade-token-admin-write', scope='write', expires=soon),
        'member-read': OAuth2AccessToken.objects.create(user=member, token='upgrade-token-member-read', scope='read', expires=soon),
        'member-expired': OAuth2AccessToken.objects.create(user=member, token='upgrade-token-member-expired', scope='write', expires=long_ago),
        'of-application': OAuth2AccessToken.objects.create(
            user=admin, token='upgrade-token-of-application', scope='write', expires=soon, application=application
        ),
    }
json.dump(
    {
        'users': ['upgrade-admin', 'upgrade-member'],
        'hosts': 5,
        'credential_password': 'the-secret-password',
        'settings': ['SOCIAL_AUTH_OIDC_KEY', 'SOCIAL_AUTH_OIDC_OIDC_ENDPOINT'],
        'tokens': {name: {'plain': token.token, 'user': token.user.username, 'scope': token.scope} for name, token in tokens.items()},
    },
    open(os.path.join(os.environ.get('STATE_DIR', '/state'), 'seed.json'), 'w'),
)
print('seeded', Organization.objects.count(), 'organizations,', User.objects.count(), 'users,', Host.objects.count(), 'hosts,', len(tokens), 'tokens')
