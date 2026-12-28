#!/usr/bin/env bash
# Resolve tested CN release tags in Shenzhen ACR and emit VPC digest references.
set -euo pipefail

output_file=${GITHUB_OUTPUT:?Missing GITHUB_OUTPUT}
head_sha=${GITHUB_SHA:?Missing GITHUB_SHA}
registry=${ACR_REGISTRY:?Missing ACR_REGISTRY}
vpc_registry=${ACR_VPC_REGISTRY:?Missing ACR_VPC_REGISTRY}
namespace=${ACR_NAMESPACE:?Missing ACR_NAMESPACE}

[[ $registry =~ ^[a-z0-9-]+\.cn-shenzhen\.(personal\.cr\.)?aliyuncs\.com$ ]] ||
    { echo "Invalid Shenzhen ACR_REGISTRY: $registry" >&2; exit 1; }
[[ $vpc_registry == "${registry%%.*}-vpc.${registry#*.}" ]] ||
    { echo "ACR_VPC_REGISTRY must point to the same Shenzhen ACR instance" >&2; exit 1; }
[[ $namespace =~ ^[a-z0-9][a-z0-9._-]*$ ]] ||
    { echo "Invalid ACR_NAMESPACE: $namespace" >&2; exit 1; }

target_sha=$head_sha
version=${TARGET_VERSION:-}
if [[ -n $version ]]; then
    [[ $version =~ ^[0-9a-fA-F]{7,40}$ ]] ||
        { echo "Invalid version: expected a 7–40 character commit SHA" >&2; exit 1; }
    target_sha=$(git rev-parse --verify "${version}^{commit}") || exit 1
    git merge-base --is-ancestor "$target_sha" "$head_sha" ||
        { echo "Target $target_sha is not an ancestor of main $head_sha" >&2; exit 1; }
fi

resolve_tag() {
    local tag=$1
    shift
    local pair repo image inspection digest
    local refs=()
    for pair in "$@"; do
        repo=${pair#*=}
        image="$registry/$namespace/$repo:$tag"
        if ! inspection=$(docker buildx imagetools inspect "$image"); then
            echo "[resolve] unavailable: $image" >&2
            return 1
        fi
        digest=$(awk '/^Digest:/ {print $2; exit}' <<< "$inspection")
        if [[ ! $digest =~ ^sha256:[0-9a-f]{64}$ ]]; then
            echo "[resolve] invalid digest for $image" >&2
            return 1
        fi
        refs+=("${pair%%=*}=$vpc_registry/$namespace/$repo@$digest")
    done
    printf '%s\n' "${refs[@]}"
}

resolve_group() {
    local group=$1
    shift
    local repos=()
    while [[ $1 != -- ]]; do
        repos+=("$1")
        shift
    done
    shift
    local group_sha refs
    group_sha=$(git log --first-parent -n 1 --format=%H "$target_sha" -- "$@")
    group_sha=${group_sha:-$target_sha}

    # All images in a group must come from one tested build revision.
    if refs=$(resolve_tag "$group_sha" "${repos[@]}"); then
        echo "[resolve] $group ready at $group_sha" >&2
    elif [[ $group_sha != "$target_sha" ]] && refs=$(resolve_tag "$target_sha" "${repos[@]}"); then
        echo "[resolve] $group ready at manually built target $target_sha" >&2
    else
        echo "[resolve] $group is incomplete in Shenzhen ACR; wait for its CN build or select a retained release" >&2
        return 1
    fi
    printf '%s\n' "$refs"
}

server=$(resolve_group server \
    server=duxue-server math=duxue-math sandbox=duxue-html-sandbox \
    -- duxue-server .github/workflows/server-deploy.yml .github/workflows/cn-managed-build.yml scripts/cn-managed-build.sh)
admin=$(resolve_group admin \
    admin=duxue-admin executor=duxue-agent-executor \
    -- duxue-admin duxue-server/app duxue-server/agent_specs duxue-server/requirements.txt \
    .github/workflows/admin-deploy.yml .github/workflows/admin-ci.yml .github/workflows/cn-managed-build.yml scripts/cn-managed-build.sh)
web=$(resolve_group web \
    web=duxue-guardian-web \
    -- duxue-web .github/workflows/guardian-web-deploy.yml .github/workflows/guardian-web-ci.yml .github/workflows/cn-managed-build.yml scripts/cn-managed-build.sh)

printf 'target_sha=%s\n%s\n%s\n%s\n' "$target_sha" "$server" "$admin" "$web" >> "$output_file"
