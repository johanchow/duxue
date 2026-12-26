#!/usr/bin/env bash
# Runs in a staged, immutable release directory. Secrets stay in host env files.
set -euo pipefail
umask 077
role=$1
action=$2
root=/home/duxue
release=$PWD
server=$root/duxue-server
admin=$root/duxue-admin
web=$root/duxue-web
marker=/var/www/duxue-maintenance/active
set -a
source ./images.env
set +a
env_name=.env.prod
if [[ $action == check ]]; then env_name=.env.prod.next; fi
export ENV_FILE="$server/$env_name"
files=(-f "$release/duxue-server/docker-compose.yml")
case "$role" in
    api)
        files+=(-f "$release/duxue-server/docker-compose.math.yml" -f "$release/duxue-server/docker-compose.guardian-web.yml")
        domains=(duxuelai.xyz create.duxuelai.xyz) ;;
    worker)
        files+=(-f "$release/duxue-server/docker-compose.math.yml" -f "$release/duxue-server/docker-compose.sandbox.yml") ;;
    beat) domains=(admin.duxuelai.xyz) ;;
    *) exit 2 ;;
esac

srv() {
    docker compose -p duxue-server --project-directory "$server" "${files[@]}" --profile "$role" "$@"
}
control() {
    ADMIN_VPC_IP=172.27.54.16 docker compose -p duxue-admin --env-file "$admin/$env_name" \
        -f "$release/duxue-admin/deploy/docker-compose.yml" \
        -f "$release/duxue-admin/deploy/docker-compose.schedule.yml" "$@"
}
frontend() {
    local opts=()
    if [[ -f $web/web.env ]]; then opts+=(--env-file "$web/web.env"); fi
    docker compose -p duxue-guardian-web "${opts[@]}" -f "$release/duxue-web/deploy/docker-compose.yml" "$@"
}
up=(-d --no-build --pull never --wait --wait-timeout 180)

case "$role:$action" in
    *:prepare|*:check)
        test -r "$ENV_FILE"
        mkdir -p "$server/var/admin"
        if [[ $role != worker && $action == prepare ]]; then
            test -w "${marker%/*}"
            test ! -e "$marker"
        fi
        export DOCKER_CONFIG
        DOCKER_CONFIG=$(mktemp -d)
        trap 'rm -rf "$DOCKER_CONFIG"' EXIT
        registry=${3:?Missing image registry}
        registry_user=${4:?Missing image registry username}
        docker login "$registry" -u "$registry_user" --password-stdin
        srv config --quiet
        srv pull
        # Use the tools service: no fixed Web network address or live service ports.
        srv --profile tools run --rm --no-deps -T migrate python - <<'PY'
import hashlib
import os
from urllib.parse import urlsplit
from redis import Redis
from app.bootstrap.settings import settings
from app.infrastructure.persistence.database import engine
db = urlsplit(settings.database_url)
broker = urlsplit(settings.redis_url)
if (settings.app_env != "production" or settings.deploy_region != "cn"
        or db.path != "/duxue-prod" or settings.storage_backend != "oss"
        or os.getenv("AGENT_CONFIG_SOURCE_URL") != "http://172.27.54.16:3021/api/internal"):
    raise SystemExit("Wrong CN production configuration")
with engine.connect() as connection:
    connection.exec_driver_sql("SELECT 1")
with Redis.from_url(settings.redis_url, socket_timeout=3, socket_connect_timeout=3) as r:
    r.ping()
print("backend=" + hashlib.sha256(str((db.hostname, db.port or 5432,
                                       broker.hostname, broker.port or 6379)).encode()).hexdigest())
PY
        if [[ $role == api ]]; then
            docker network inspect duxue-guardian-web-upstream >/dev/null
            frontend pull
        elif [[ $role == beat ]]; then
            # Old single-node producers must be retired manually before cutover.
            old=$(docker ps --filter label=com.docker.compose.project=duxue-server \
                --format '{{.Label "com.docker.compose.service"}}')
            old_web=$(docker ps -q --filter label=com.docker.compose.project=duxue-guardian-web)
            if [[ $action == prepare ]] && { [[ -n $old_web ]] || grep -Eq '^(api|worker|solving-worker)$' <<< "$old"; }; then
                echo 'Old single-node services still running on Schedule' >&2
                exit 1
            fi
            control pull
        fi
        ;;
    api:fence|beat:fence)
        touch "$marker"
        for domain in "${domains[@]}"; do
            path=/
            if [[ $domain == duxuelai.xyz ]]; then path=/api/readyz; fi
            code=$(curl -sS --max-time 8 --resolve "$domain:443:127.0.0.1" \
                -o /dev/null -w '%{http_code}' "https://$domain$path")
            [[ $code == 503 ]] || { echo "$domain: maintenance gate inactive" >&2; exit 1; }
        done
        ;;
    beat:stop-beat) srv stop beat ;;
    api:stop-online)
        frontend stop
        srv stop
        ;;
    worker:drain)
        # Check active, reserved and scheduled jobs before stopping their dependencies.
        for service in worker solving-worker; do
            running=$(srv ps --status running -q "$service")
            if [[ -n $running ]]; then
                srv exec -T "$service" python - <<'PY'
import socket
from app.workers.celery_tasks import celery_app
name = "celery@" + socket.gethostname()
check = celery_app.control.inspect(destination=[name], timeout=5)
for query in (check.active, check.reserved, check.scheduled):
    if (query() or {}).get(name) != []:
        raise SystemExit(f"{name}: busy or not responding; do not migrate")
PY
            fi
        done
        srv stop
        srv run --rm --no-deps -T worker python - <<'PY'
from redis import Redis
from app.bootstrap.settings import settings
prefix = settings.redis_key_prefix
if settings.app_env != "production" or prefix != "duxue:prod:":
    raise SystemExit("Expected production broker")
with Redis.from_url(settings.redis_url, socket_timeout=3, socket_connect_timeout=3) as r:
    if r.hlen(prefix + "unacked") or any(r.llen(prefix + q + suffix) for q in ("celery", "solving")
                               for suffix in ("", "\x06\x163", "\x06\x166", "\x06\x169")):
        raise SystemExit("Broker not drained; do not migrate")
PY
        ;;
    beat:migrate)
        control stop
        control run --rm --no-deps -T admin node ops/setup.cjs migrate
        srv --profile tools run --rm --no-deps -T migrate
        control up "${up[@]}"
        ;;
    beat:activate-promotion)
        digest=${3:?Missing promotion digest}
        [[ $digest =~ ^[0-9a-f]{64}$ ]] || { echo "Invalid promotion digest: $digest" >&2; exit 1; }
        control exec -T admin node ops/setup.cjs activate-promotion \
            --digest "$digest" --region cn --min-instances 0 --wait-seconds 0
        ;;
    *:preflight)
        srv run --rm --no-deps -T -e AGENT_PREFLIGHT_REQUIRE_LIVE=1 "$role" python -m app.agent_specs preflight
        ;;
    worker:start)
        srv up "${up[@]}"
        for service in worker solving-worker; do
            srv exec -T "$service" sh -ec 'python -m celery -A app.workers.celery_tasks inspect ping -d "celery@$(hostname)" --timeout=10'
        done
        ;;
    api:start)
        srv up "${up[@]}"
        frontend up "${up[@]}"
        curl -fsS --max-time 10 http://127.0.0.1:8000/readyz
        curl -fsS --max-time 10 http://127.0.0.1:3031/ -o /dev/null
        ;;
    beat:start)
        curl -fsS --max-time 10 http://127.0.0.1:3021/api/health
        srv up "${up[@]}"
        ;;
    api:open|beat:open)
        rm "$marker"
        ;;
    *) exit 2 ;;
esac
if [[ $action == start ]]; then
    ln -sfn "$release" "$root/current-cn.next"
    mv -Tf "$root/current-cn.next" "$root/current-cn"
fi
