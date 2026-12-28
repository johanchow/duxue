#!/usr/bin/env bash
set -euo pipefail

action=${1:?Expected trigger or publish}
group=${2:?Expected server, admin, or web}
revision=${GITHUB_SHA:?Missing GITHUB_SHA}
build_id="${GITHUB_RUN_ID:?Missing GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT:?Missing GITHUB_RUN_ATTEMPT}"

case "$group" in
    server)
        images=(duxue-server duxue-math duxue-html-sandbox)
        recipes=(duxue-server/Dockerfile duxue-server/math_executor/Dockerfile duxue-server/html_sandbox_executor/Dockerfile)
        destinations=(duxue-server/Dockerfile duxue-server/Dockerfile.cn-math duxue-server/Dockerfile.cn-sandbox)
        ;;
    admin)
        images=(duxue-admin duxue-agent-executor)
        recipes=(duxue-admin/Dockerfile duxue-admin/Dockerfile.executor)
        destinations=(duxue-admin/Dockerfile Dockerfile.cn-executor)
        ;;
    web)
        images=(duxue-guardian-web)
        recipes=(duxue-web/Dockerfile)
        destinations=("${recipes[@]}")
        ;;
    *) echo "Unknown CN image group: $group" >&2; exit 2 ;;
esac

mirror_dockerfile() {
    # These linux/amd64 manifests match the official upstream images.
    # Only the generated ACR source branch uses this mirror.
    sed \
        -e 's|^FROM python:3\.12-slim$|FROM m.daocloud.io/docker.io/library/python@sha256:c0f2c86bffc717a7b42cb53ff6022ff5f51f25f355ef496fca4b06b316e78fcd|' \
        -e 's|^ARG PYTHON_BASE=python:3\.12-slim$|ARG PYTHON_BASE=m.daocloud.io/docker.io/library/python@sha256:c0f2c86bffc717a7b42cb53ff6022ff5f51f25f355ef496fca4b06b316e78fcd|' \
        -e 's|^FROM python:3\.13-slim$|FROM m.daocloud.io/docker.io/library/python@sha256:493c6c74ffc9a9c235ac232846b1fef2820e08dcdf3ac3218b31a9ca074ff66d|' \
        -e 's|^FROM node:22\.21\.1-bookworm-slim |FROM m.daocloud.io/docker.io/library/node@sha256:650d460b4e6b02411caa0e563838f07fafc9792314d5091859d837d8b070712b |'
}

if [[ $action == trigger ]]; then
    # Generate from the exact tested tree. The console rule uses fixed branches and Dockerfile names.
    for i in "${!recipes[@]}"; do
        git show "$revision:${recipes[i]}" | mirror_dockerfile > "${destinations[i]}"
        printf '\nLABEL org.opencontainers.image.revision="%s" io.duxue.cn-build="%s"\n' \
            "$revision" "$build_id" >> "${destinations[i]}"
    done
    git add -f -- "${destinations[@]}"
    ref="refs/heads/acr-build-cn-$group"
    previous=$(git ls-remote origin "$ref" | cut -f 1)
    commit=$(git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
        commit-tree "$(git write-tree)" -p "$revision" -m "ACR CN $group build $build_id")
    git push --force-with-lease="$ref:$previous" origin "$commit:$ref"
    exit
fi

[[ $action == publish ]] || { echo "Unknown CN build action: $action" >&2; exit 2; }
registry=${ACR_REGISTRY:?Missing ACR_REGISTRY}
namespace=${ACR_NAMESPACE:?Missing ACR_NAMESPACE}
[[ $registry =~ ^[a-z0-9-]+\.cn-shenzhen\.personal\.cr\.aliyuncs\.com$ && $namespace =~ ^[a-z0-9][a-z0-9._-]*$ ]] ||
    { echo "Expected a Shenzhen ACR Personal Edition repository" >&2; exit 2; }

get_digest() {
    docker buildx imagetools inspect "$1" | awk '/^Digest:/ {print $2}'
}

refs=()
deadline=$((SECONDS + ${CN_BUILD_WAIT_SECONDS:-1200}))
for image in "${images[@]}"; do
    repo="$registry/$namespace/$image"
    while :; do
        if digest=$(get_digest "$repo:cn-candidate" 2>/dev/null) &&
            [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] &&
            docker buildx imagetools inspect "$repo@$digest" --format '{{json .Image}}' 2>/dev/null |
                jq -e --arg revision "$revision" --arg build_id "$build_id" '
                    .os == "linux" and .architecture == "amd64"
                    and .config.Labels["org.opencontainers.image.revision"] == $revision
                    and .config.Labels["io.duxue.cn-build"] == $build_id
                ' >/dev/null; then
            refs+=("$repo@$digest")
            break
        fi
        if ((SECONDS >= deadline)); then
            echo "Timed out waiting for $repo:cn-candidate for build $build_id. Check the ACR build log." >&2
            exit 1
        fi
        sleep 15
    done
done

if [[ $group == web ]]; then
    bash duxue-web/tests/image-smoke.sh "${refs[0]}"
fi

# Promote the verified manifest in the same repository. No image layers are pushed by Actions.
for ref in "${refs[@]}"; do
    release="${ref%@*}:$revision"
    docker buildx imagetools create --prefer-index=false --tag "$release" "$ref"
    [[ $(get_digest "$release") == "${ref#*@}" ]] ||
        { echo "Published digest did not match the verified image: $release" >&2; exit 1; }
done
