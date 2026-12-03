#!/usr/bin/env bash
set -euo pipefail

script=$(cd "$(dirname "$0")/../deploy" && pwd)/deploy.sh
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
export DEPLOY_TEST_LOG="$fixture/commands"
mkdir "$fixture/bin" "$fixture/first" "$fixture/second" "$fixture/empty"

cat > "$fixture/bin/docker" <<'MOCK'
#!/bin/sh
set -eu
if [ "$1" = image ]; then exit 0; fi
case "$1 $2 $3 $4 $6" in
    'compose --project-name duxue-guardian-web --env-file -f') ;;
    *) exit 2 ;;
esac
printf '%s %s\n' "$8" "$(cat "$5")" >> "$DEPLOY_TEST_LOG"
if [ "$8" = pull ] && [ "${FAIL_PULL:-0}" = 1 ]; then exit 1; fi
if [ "$8" = up ] && [ "$(cat "$5")" = GUARDIAN_WEB_IMAGE=bad-start ]; then exit 1; fi
MOCK
cat > "$fixture/bin/curl" <<'MOCK'
#!/bin/sh
test "${FAIL_HTTPS:-0}" = 0
MOCK
chmod +x "$fixture/bin/docker" "$fixture/bin/curl"
export PATH="$fixture/bin:$PATH"

sh "$script" "$fixture" "$fixture/first" first
test "$(readlink "$fixture/current")" = "$fixture/first"

if FAIL_PULL=1 sh "$script" "$fixture" "$fixture/second" bad-pull; then exit 1; fi
test "$(readlink "$fixture/current")" = "$fixture/first"
test "$(tail -n 1 "$DEPLOY_TEST_LOG")" = 'pull GUARDIAN_WEB_IMAGE=bad-pull'

if sh "$script" "$fixture" "$fixture/second" bad-start; then exit 1; fi
test "$(readlink "$fixture/current")" = "$fixture/first"
test "$(tail -n 1 "$DEPLOY_TEST_LOG")" = 'up GUARDIAN_WEB_IMAGE=first'

if FAIL_HTTPS=1 sh "$script" "$fixture" "$fixture/second" bad-https; then exit 1; fi
test "$(readlink "$fixture/current")" = "$fixture/first"
test "$(tail -n 1 "$DEPLOY_TEST_LOG")" = 'up GUARDIAN_WEB_IMAGE=first'

if FAIL_HTTPS=1 sh "$script" "$fixture/empty" "$fixture/second" first-unhealthy; then exit 1; fi
test ! -e "$fixture/empty/current"
test "$(tail -n 1 "$DEPLOY_TEST_LOG")" = 'down GUARDIAN_WEB_IMAGE=first-unhealthy'

sh "$script" "$fixture" "$fixture/second" second
test "$(readlink "$fixture/current")" = "$fixture/second"
