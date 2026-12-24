#!/bin/bash
# Upgrade test with the images of real releases: a database made by AWX 24.6.1 (or Belfry 1.3.3) is migrated by the code of this checkout.
#
#   run.sh old <image>...   start PostgreSQL, migrate it with each image in turn (the first one also seeds objects and tokens)
#   run.sh new <devel image>  migrate with the code of this checkout (mounted into the devel image), twice, then verify
#
# EXPECT_TOKENS=kept|lost tells verify.py whether the tokens of AWX must still work, EXPECT_LEGACY_SETTINGS=kept|none whether the old login
# settings must be kept as LEGACY_AUTH__ (neither in a database that Belfry 1.3.x migrated: it dropped tokens and these settings).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
work=${UPGRADE_TEST_DIR:-/tmp/upgrade-test}
network=upgrade-net
db=upgrade-db

# settings and key of the database, the state directory
common=(--network "$network" -v "$work/conf:/etc/tower/conf.d:ro" -v "$work/settings.py:/etc/tower/settings.py:ro" -v "$work/SECRET_KEY:/etc/tower/SECRET_KEY:ro" -v "$work/state:/state" -e AWX_LOGGING_MODE=stdout)

prepare() {
    rm -rf "$work"; mkdir -p "$work/conf" "$work/state"
    head -c 32 /dev/urandom | base64 > "$work/SECRET_KEY"
    # AWX 24.6.1 insists on /etc/tower/settings.py (the operator mounts it); Belfry reads both places
    cat > "$work/conf/upgrade_test.py" <<PY
DATABASES = {'default': {'ENGINE': 'awx.main.db.profiled_pg', 'NAME': 'awx', 'USER': 'awx', 'PASSWORD': 'awxpass', 'HOST': '$db', 'PORT': 5432, 'OPTIONS': {'sslmode': 'disable'}}}
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
SECRET_KEY = open('/etc/tower/SECRET_KEY').read().strip()
PY
    cp "$work/conf/upgrade_test.py" "$work/settings.py"
    chmod -R a+rX "$work"; chmod a+rwx "$work/state"
    docker network inspect $network > /dev/null 2>&1 || docker network create $network > /dev/null
    docker rm -f $db > /dev/null 2>&1 || true
    docker run -d --name $db --network $network -e POSTGRES_USER=awx -e POSTGRES_PASSWORD=awxpass -e POSTGRES_DB=awx postgres:15 > /dev/null
    until docker exec $db pg_isready -U awx -d awx > /dev/null 2>&1; do sleep 1; done
}

old() {
    prepare
    local first=1
    for image in "$@"; do
        echo "::group::migrate with $image"
        docker run --rm "${common[@]}" "$image" awx-manage migrate --noinput
        if [ $first = 1 ]; then
            docker run --rm -i "${common[@]}" "$image" awx-manage shell < "$here/seed.py"
            first=0
        fi
        echo "::endgroup::"
    done
}

new() {
    local image=$1
    local run=(docker run --rm -u "$(id -u)" "${common[@]}" -v "$repo:/awx_devel:Z" -v "$here:/upgrade-test:ro" -e EXPECT_TOKENS="${EXPECT_TOKENS:-kept}" -e EXPECT_LEGACY_SETTINGS="${EXPECT_LEGACY_SETTINGS:-kept}" --workdir=/awx_devel "$image")
    echo "::group::migrate with the code of this checkout"
    "${run[@]}" bash -c 'make awx-link > /dev/null && awx-manage migrate --noinput'
    echo "::endgroup::"
    echo "::group::second run, check, verify"
    # shellcheck disable=SC2016  # the command runs inside the container
    "${run[@]}" bash -c 'out=$(awx-manage migrate --noinput) && echo "$out" && echo "$out" | grep -q "No migrations to apply" \
        && awx-manage migrate --check && awx-manage check && ! awx-manage showmigrations | grep -q "\[ \]" && awx-manage shell < /upgrade-test/verify.py'
    echo "::endgroup::"
}

case "${1:-}" in
    old) shift; old "$@" ;;
    new) shift; new "$@" ;;
    *) echo "usage: $0 old <image>... | new <devel image>" >&2; exit 2 ;;
esac
