#!/bin/bash
# Runs in the devel image after the first migration: a second migrate does nothing, --check says nothing is pending (exit 0), the
# system check passes, no migration is unapplied, and verify.py is happy.
set -eu
out=$(awx-manage migrate --noinput 2>&1)
echo "$out" | grep -q "No migrations to apply" || { echo "FAIL a second migrate did something:"; echo "$out" | tail -5; exit 1; }
echo "ok   a second migrate has nothing to do"
awx-manage migrate --check > /dev/null 2>&1 || { echo "FAIL migrate --check after the migration does not exit 0"; exit 1; }
echo "ok   after: --check exits 0"
awx-manage check > /dev/null 2>&1 || { echo "FAIL awx-manage check"; exit 1; }
if awx-manage showmigrations 2> /dev/null | grep -q '\[ \]'; then echo "FAIL showmigrations still lists unapplied migrations"; exit 1; fi
echo "ok   no migration is left unapplied"
awx-manage shell < /upgrade-test/verify.py
