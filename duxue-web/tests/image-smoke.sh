#!/usr/bin/env bash
set -euo pipefail

image=$1
volume="guardian-web-smoke-$$"
container=
docker volume create "$volume" >/dev/null
cleanup() {
    if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
    docker volume rm "$volume" >/dev/null
}
trap cleanup EXIT
container=$(docker run -d --rm -p '127.0.0.1::3031' \
    -e GUARDIAN_WEB_ORIGIN=https://create.duxuelai.xyz \
    -e DUXUE_WEB_SESSION_DIR=/var/lib/guardian-web/sessions \
    -v "$volume:/var/lib/guardian-web/sessions" "$image")
origin="http://$(docker port "$container" 3031/tcp)"
if ! homepage=$(curl --fail --silent --show-error --retry 8 --retry-delay 1 \
    --retry-all-errors --max-time 5 "$origin/"); then
    docker logs "$container"
    exit 1
fi
asset=$(printf '%s' "$homepage" | sed -n 's|.*src="\(/_next/static/[^"]*\.js\)".*|\1|p' | sed -n '1p')
test -n "$asset"
curl --fail --silent --show-error "$origin$asset" -o /dev/null
test "$(curl -sS -o /dev/null -w '%{http_code}' "$origin/api/session")" = 401
test "$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H 'Origin: https://other.example' \
    "$origin/api/auth/email-code/send")" = 403
docker exec "$container" node -e '
    const fs = require("node:fs");
    const assert = require("node:assert/strict");
    const dir = process.env.DUXUE_WEB_SESSION_DIR;
    assert.notEqual(process.getuid(), 0);
    assert.equal(fs.statSync(dir).mode & 0o777, 0o700);
    fs.accessSync(dir, fs.constants.W_OK);
'
