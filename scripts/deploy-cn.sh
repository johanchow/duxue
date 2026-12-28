#!/usr/bin/env bash
# Run from the checked-out revision on the release runner.
set -euo pipefail
umask 077
case "${DEPLOY_MODE:-}" in
    check-cn) prepare=check ;;
    deploy-cn) prepare=prepare ;;
    *) echo "Expected check-cn or deploy-cn" >&2; exit 2 ;;
esac
release_sha=${TARGET_SHA:-$GITHUB_SHA}
[[ $GITHUB_REF == refs/heads/main && $release_sha =~ ^[0-9a-f]{40}$ ]]
registry=${IMAGE_REGISTRY:?Missing Shenzhen ACR VPC registry}
registry_user=${IMAGE_REGISTRY_USERNAME:?Missing image registry username}
registry_password=${IMAGE_REGISTRY_PASSWORD:?Missing image registry password}
[[ $registry =~ ^[a-z0-9-]+-vpc\.cn-shenzhen\.(personal\.cr\.)?aliyuncs\.com$ ]] ||
    { echo "Invalid Shenzhen ACR VPC IMAGE_REGISTRY: $registry" >&2; exit 1; }
[[ $registry_user =~ ^[a-zA-Z0-9_.@+-]+$ && -n $registry_password ]] ||
    { echo "Missing or invalid image registry credentials" >&2; exit 1; }
release="/home/duxue/releases/$release_sha-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf '%s\n' "${DEPLOY_SSH_PRIVATE_KEY:?}" > "$tmp/key"
printf '%s\n' "${DEPLOY_KNOWN_HOSTS:?}" > "$tmp/known_hosts"
unset DEPLOY_SSH_PRIVATE_KEY
for key in DUXUE_SERVER_IMAGE DUXUE_MATH_IMAGE DUXUE_HTML_SANDBOX_IMAGE \
    DUXUE_ADMIN_IMAGE DUXUE_ADMIN_EXECUTOR_IMAGE GUARDIAN_WEB_IMAGE; do
    image=${!key:-}
    [[ $image == "$registry/"* && ${image#"$registry/"} =~ ^[a-zA-Z0-9_.-]+/duxue-[a-z-]+@sha256:[0-9a-f]{64}$ ]] ||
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
    remote "$1" "cd '$release' && bash scripts/deploy-cn-node.sh '$1' '$2' '$registry' '$registry_user'"
}

promote_digest=$(printf '%s' "${PROMOTE_DIGEST:-}" | tr -d '[:space:]')
if [[ -n $promote_digest && ! $promote_digest =~ ^[0-9a-f]{64}$ ]]; then
    echo "Invalid PROMOTE_DIGEST (expected 64-char sha256 hex): $promote_digest" >&2
    exit 1
fi

stage_and_prepare() {
    local role=$1
    tar -cf - scripts/deploy-cn-node.sh duxue-server/docker-compose{,.math,.sandbox,.guardian-web}.yml \
        duxue-admin/deploy/docker-compose{,.schedule}.yml duxue-web/deploy/docker-compose.yml \
        -C "$tmp" images.env |
        remote "$role" "umask 077 && mkdir -p '$release' && tar -xf - -C '$release'"
    printf '%s\n' "$registry_password" | node "$role" "$prepare" > "$tmp/$role.log" 2> "$tmp/$role.err"
}

roles=(beat worker api)
pids=()
for role in "${roles[@]}"; do
    stage_and_prepare "$role" &
    pids+=("$!")
done
failed=0
for i in "${!roles[@]}"; do
    role=${roles[$i]}
    if ! wait "${pids[$i]}"; then
        failed=1
    fi
    cat "$tmp/$role.err" >&2
    cat "$tmp/$role.log"
done
unset registry_password IMAGE_REGISTRY_PASSWORD
(( failed == 0 )) || exit 1

for role in "${roles[@]}"; do
    backend=$(sed -n 's/^backend=//p' "$tmp/$role.log")
    [[ $backend =~ ^[a-f0-9]{64}$ && $backend == "${baseline:-$backend}" ]] ||
        { echo "Missing or inconsistent database/broker on $role" >&2; exit 1; }
    baseline=$backend
done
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
if [[ -n $promote_digest ]]; then
    echo "[beat] activate-promotion ($promote_digest)" >&2
    remote beat "cd '$release' && bash scripts/deploy-cn-node.sh beat activate-promotion '$promote_digest'"
fi
for role in beat worker api; do
    result=$(node "$role" preflight)
    digest=$(printf '%s\n' "$result" | sed -n 's/^Admin配置已验证：//p')
    [[ -n $digest && $digest == "${expected:-$digest}" ]] ||
        { echo "Missing or inconsistent Admin release on $role" >&2; exit 1; }
    expected=$digest
done
if [[ -n $promote_digest && $expected != "$promote_digest" ]]; then
    echo "Preflight digest ($expected) does not match PROMOTE_DIGEST ($promote_digest)" >&2
    exit 1
fi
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
