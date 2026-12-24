"""Checks a database that was seeded by AWX 24.6.1 or Belfry 1.3.3 and migrated by this code. Run with: awx-manage shell < verify.py

The tokens of AWX 24.6.1 must keep working; in Belfry 1.3.3 they were dropped (EXPECT_TOKENS=lost). EXPECT_LEGACY_SETTINGS=none skips the check of the kept login settings. Prints one line per check, exits
with an error on the first failure.
"""

import json
import os
import sys

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client

from awx.conf.models import Setting
from awx.main.models import Credential, Host

seed = json.load(open(os.path.join(os.environ.get('STATE_DIR', '/state'), 'seed.json')))
expect_tokens = os.environ.get('EXPECT_TOKENS', 'kept') == 'kept'
# Only when this code is the first Belfry version that migrates the database: Belfry 1.3.x deleted these settings (they are not kept)
expect_legacy = os.environ.get('EXPECT_LEGACY_SETTINGS', 'kept') == 'kept'
settings.ALLOWED_HOSTS = ['*']
failures = []


def check(name, condition):
    print(('ok   ' if condition else 'FAIL ') + name)
    if not condition:
        failures.append(name)


check('users', set(seed['users']) <= set(User.objects.values_list('username', flat=True)))
check('hosts', Host.objects.filter(name__endswith='.example.com').count() == seed['hosts'])
credential = Credential.objects.get(name='Upgrade Credential')
check('credential password decrypts', credential.get_input('password') == seed['credential_password'])
keys = set(Setting.objects.values_list('key', flat=True))
if expect_legacy:
    check('old login settings kept as LEGACY_AUTH__', all(f'LEGACY_AUTH__{key}' in keys for key in seed['settings']))
    check('old login settings are not live settings any more', not any(key in keys for key in seed['settings']))

client = Client()
for name, token in seed['tokens'].items():
    me = client.get('/api/v2/me/', HTTP_AUTHORIZATION=f'Bearer {token["plain"]}', secure=True)
    works = me.status_code == 200 and me.json()['results'][0]['username'] == token['user']
    should_work = expect_tokens and name in ('admin-write', 'member-read')
    check(f'token {name}: {"works" if should_work else "is refused"}', works == should_work)
    if should_work:
        write = client.post(
            '/api/v2/tokens/', {'description': 'after upgrade'}, content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {token["plain"]}', secure=True
        )
        check(f'token {name}: scope {token["scope"]} is enforced', (write.status_code == 201) == (token['scope'] == 'write'))
sys.exit(1 if failures else 0)
