#!/bin/bash
# Runs in the devel image before the migration: `migrate --check` must say "pending" (exit 1), --plan and showmigrations must work with the
# history of the old release, and none of them may write.
set -u
# the checkout is mounted into the devel image; awx-manage needs its package metadata
[ -d /awx_devel/awx.egg-info ] || python3.14 /awx_devel/tools/scripts/egg_info_dev > /dev/null 2>&1
rows() { awx-manage shell -c "from django.db import connection; c = connection.cursor(); c.execute('select count(*) from django_migrations'); print('rows', c.fetchone()[0])" 2> /dev/null | sed -n 's/^rows //p'; }

before=$(rows)
awx-manage migrate --check > /dev/null 2>&1
code=$?
if [ "$code" != 1 ]; then echo "FAIL migrate --check before the migration exited with $code, expected 1 (pending)"; exit 1; fi
awx-manage migrate --plan > /dev/null 2>&1 || { echo "FAIL migrate --plan does not work with the old history"; exit 1; }
awx-manage showmigrations > /dev/null 2>&1 || { echo "FAIL showmigrations does not work with the old history"; exit 1; }
test "$(rows)" = "$before" || { echo "FAIL --check, --plan or showmigrations changed the migration history"; exit 1; }
echo "ok   before: --check says pending (exit 1), --plan and showmigrations work, nothing was written"
