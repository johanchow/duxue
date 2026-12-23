#!/usr/bin/env bash
# Run from the checked-out revision on the release runner.
set -euo pipefail
umask 077
case "${DEPLOY_MODE:-}" in
    check-cn) prepare=check ;;
    deploy-cn) prepare=prepare ;;
    *) echo "Expected check-cn or deploy-cn" >&2; exit 2 ;;
esac
[[ $GITHUB_REF == refs/heads/main && $GITHUB_SHA =~ ^[0-9a-f]{40}$ ]]
[[ $GITHUB_ACTOR =~ ^[a-zA-Z0-9_-]+$ && -n ${GHCR_TOKEN:?} ]]
release="/home/duxue/releases/$GITHUB_SHA-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf '%s\n' "${DEPLOY_SSH_PRIVATE_KEY:?}" > "$tmp/key"
printf '%s\n' "${DEPLOY_KNOWN_HOSTS:?}" > "$tmp/known_hosts"
unset DEPLOY_SSH_PRIVATE_KEY
for key in DUXUE_SERVER_IMAGE DUXUE_MATH_IMAGE DUXUE_HTML_SANDBOX_IMAGE \
    DUXUE_ADMIN_IMAGE DUXUE_ADMIN_EXECUTOR_IMAGE GUARDIAN_WEB_IMAGE; do
    [[ ${!key} =~ ^ghcr.io/[a-zA-Z0-9_.-]+/duxue-[a-z-]+@sha256:[0-9a-f]{64}$ ]] ||
        { echo "Missing or invalid image digest: $key" >&2; exit 1; }
    printf '%s=%s\n' "$key" "${!key}" >> "$tmp/images.env"
done

remote() {
    local host
    case "$1" in
        api) host=47.112.196.243 ;;
        worker) host=47.112.208.176 ;;
        beat) host=47.107.176.107 ;;
        *) return 2 ;;
    esac
    shift
    ssh -o BatchMode=yes -o ConnectTimeout=15 -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$tmp/known_hosts" \
        -i "$tmp/key" "duxue@$host" "$@"
}

node() {
    echo "[$1] $2" >&2
    remote "$1" "cd '$release' && bash scripts/deploy-cn-node.sh '$1' '$2' '$GITHUB_ACTOR'"
}

for role in beat worker api; do
    tar -cf - scripts/deploy-cn-node.sh duxue-server/docker-compose{,.math,.sandbox,.guardian-web}.yml \
        duxue-admin/deploy/docker-compose{,.schedule}.yml duxue-web/deploy/docker-compose.yml \
        -C "$tmp" images.env |
        remote "$role" "umask 077 && mkdir -p '$release' && tar -xf - -C '$release'"
    printf '%s\n' "$GHCR_TOKEN" | node "$role" "$prepare" | tee "$tmp/$role.log"
    backend=$(sed -n 's/^backend=//p' "$tmp/$role.log")
    [[ $backend =~ ^[a-f0-9]{64}$ && $backend == "${baseline:-$backend}" ]] ||
        { echo "Missing or inconsistent database/broker on $role" >&2; exit 1; }
    baseline=$backend
done
unset GHCR_TOKEN
if [[ $DEPLOY_MODE == check-cn ]]; then
    echo "Candidate checks passed; no cutover: $release"
    exit 0
fi

# Never clear maintenance automatically on a failed or interrupted migration.
node api fence
node beat fence
node beat stop-beat
node api stop-online
node worker drain
node beat migrate
for role in beat worker api; do
    result=$(node "$role" preflight)
    digest=$(printf '%s\n' "$result" | sed -n 's/^Admin配置已验证：//p')
    [[ -n $digest && $digest == "${expected:-$digest}" ]] ||
        { echo "Missing or inconsistent Admin release on $role" >&2; exit 1; }
    expected=$digest
done
node worker start
node api start
recover() {
    trap - ERR
    node api fence || true
    node beat fence || true
    node beat stop-beat || true
    exit 1
}
trap recover ERR
node beat start
node beat open
node api open
for url in https://duxuelai.xyz/api/readyz https://create.duxuelai.xyz/ https://admin.duxuelai.xyz/api/health; do
    curl -fsS --max-time 12 --retry 2 "$url" -o /dev/null
done
