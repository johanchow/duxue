#!/usr/bin/env bash
# Copy immutable GHCR release digests to CN ACR in parallel and emit VPC refs.
set -euo pipefail
umask 077

[[ -n ${ACR_REGISTRY:-} && -n ${ACR_VPC_REGISTRY:-} && -n ${ACR_NAMESPACE:-} ]] ||
    { echo "Missing ACR_REGISTRY, ACR_VPC_REGISTRY, or ACR_NAMESPACE" >&2; exit 1; }
[[ -n ${ACR_USERNAME:-} && -n ${ACR_PASSWORD:-} ]] ||
    { echo "Missing ACR_USERNAME or ACR_PASSWORD" >&2; exit 1; }
[[ -n ${GITHUB_ACTOR:-} && -n ${GHCR_TOKEN:-} ]] ||
    { echo "Missing GITHUB_ACTOR or GHCR_TOKEN" >&2; exit 1; }
[[ $ACR_REGISTRY =~ ^[a-z0-9.-]+\.aliyuncs\.com$ ]] ||
    { echo "Invalid ACR_REGISTRY: $ACR_REGISTRY" >&2; exit 1; }
[[ $ACR_VPC_REGISTRY =~ ^[a-z0-9-]+-vpc\.[a-z0-9-]+\.(personal\.cr\.)?aliyuncs\.com$ ]] ||
    { echo "Invalid ACR_VPC_REGISTRY: $ACR_VPC_REGISTRY" >&2; exit 1; }
[[ $ACR_NAMESPACE =~ ^[a-z0-9][a-z0-9._-]{0,63}$ ]] ||
    { echo "Invalid ACR_NAMESPACE: $ACR_NAMESPACE" >&2; exit 1; }

output_env=${SYNC_OUTPUT_ENV:-${GITHUB_ENV:?Missing GITHUB_ENV or SYNC_OUTPUT_ENV}}
tmp=$(mktemp -d)
export DOCKER_CONFIG="$tmp/docker"
mkdir -p "$DOCKER_CONFIG"
trap 'rm -rf "$tmp"' EXIT

printf '%s\n' "$GHCR_TOKEN" | docker login ghcr.io -u "$GITHUB_ACTOR" --password-stdin >/dev/null
printf '%s\n' "$ACR_PASSWORD" | docker login "$ACR_REGISTRY" -u "$ACR_USERNAME" --password-stdin >/dev/null
unset GHCR_TOKEN ACR_PASSWORD

keys=(
    DUXUE_SERVER_IMAGE
    DUXUE_MATH_IMAGE
    DUXUE_HTML_SANDBOX_IMAGE
    DUXUE_ADMIN_IMAGE
    DUXUE_ADMIN_EXECUTOR_IMAGE
    GUARDIAN_WEB_IMAGE
)

sync_one() {
    local key=$1 src=$2
    [[ $src =~ ^(ghcr\.io/[a-zA-Z0-9_.-]+/(duxue-[a-z-]+))@sha256:[0-9a-f]{64}$ ]] ||
        { echo "Invalid source image for $key: $src" >&2; return 1; }
    local src_repo=${BASH_REMATCH[1]}
    local repo=${BASH_REMATCH[2]}
    local target="${ACR_REGISTRY}/${ACR_NAMESPACE}/${repo}:cn-latest"
    # ACR Personal rejects BuildKit OCI attestation manifests (application/vnd.oci.empty.v1+json).
    # Extract the concrete linux/amd64 image manifest from the source index before copying.
    local copy_src
    copy_src=$(docker buildx imagetools inspect --raw "$src" | python3 -c '
import json, sys
src_repo, fallback = sys.argv[1], sys.argv[2]
doc = json.load(sys.stdin)
for item in doc.get("manifests", []):
    plat = item.get("platform") or {}
    ann = item.get("annotations") or {}
    if (
        plat.get("os") == "linux"
        and plat.get("architecture") == "amd64"
        and ann.get("vnd.docker.reference.type") != "attestation-manifest"
    ):
        print(src_repo + "@" + item["digest"])
        sys.exit(0)
print(fallback)
' "$src_repo" "$src")
    echo "[acr-sync] $repo <- $copy_src" >&2
    local max_attempts=${ACR_SYNC_MAX_ATTEMPTS:-3}
    local attempt=1
    local digest=""
    while true; do
        if docker buildx imagetools create -t "$target" "$copy_src" >/dev/null; then
            digest=$(docker buildx imagetools inspect "$target" | sed -n 's/^Digest:[[:space:]]*//p' | head -n 1)
            if [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]]; then
                break
            fi
            echo "[acr-sync] missing digest after syncing $repo (attempt $attempt/$max_attempts)" >&2
        else
            echo "[acr-sync] copy failed for $repo (attempt $attempt/$max_attempts)" >&2
        fi
        if (( attempt >= max_attempts )); then
            echo "Failed to sync $repo after $max_attempts attempts" >&2
            return 1
        fi
        local delay=$(( attempt * 5 ))
        sleep "$delay"
        attempt=$(( attempt + 1 ))
    done
    printf '%s=%s/%s/%s@%s\n' "$key" "$ACR_VPC_REGISTRY" "$ACR_NAMESPACE" "$repo" "$digest"
}

pids=()
for key in "${keys[@]}"; do
    sync_one "$key" "${!key:-}" > "$tmp/$key.out" 2> "$tmp/$key.err" &
    pids+=("$!")
done

failed=0
for i in "${!keys[@]}"; do
    key=${keys[$i]}
    if ! wait "${pids[$i]}"; then
        failed=1
    fi
    cat "$tmp/$key.err" >&2
done
(( failed == 0 )) || exit 1

for key in "${keys[@]}"; do
    cat "$tmp/$key.out" >> "$output_env"
done
