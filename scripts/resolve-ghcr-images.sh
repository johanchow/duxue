#!/usr/bin/env bash
# Resolve already-built GHCR image digests for each service group on main.
# Falls back to signaling need_<group>=true when REBUILD=true or any image is missing.
set -euo pipefail

output_file=${GITHUB_OUTPUT:?Missing GITHUB_OUTPUT}
owner=$(printf '%s' "${GITHUB_REPOSITORY_OWNER:?Missing GITHUB_REPOSITORY_OWNER}" | tr '[:upper:]' '[:lower:]')
head_sha=${GITHUB_SHA:?Missing GITHUB_SHA}
rebuild=${REBUILD:-false}

inspect_digest() {
    local image=$1 tag=$2
    local out digest
    if ! out=$(docker buildx imagetools inspect "${image}:${tag}" 2>/dev/null); then
        return 1
    fi
    digest=$(printf '%s\n' "$out" | sed -n 's/^Digest:[[:space:]]*//p' | head -n 1)
    [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] || return 1
    printf '%s@%s' "$image" "$digest"
}

resolve_one() {
    local repo=$1 group_sha=$2
    local image="ghcr.io/${owner}/${repo}"
    local ref
    if ref=$(inspect_digest "$image" "$group_sha"); then
        printf '%s' "$ref"
        return 0
    fi
    if [[ "$group_sha" != "$head_sha" ]] && ref=$(inspect_digest "$image" "$head_sha"); then
        printf '%s' "$ref"
        return 0
    fi
    return 1
}

resolve_group() {
    local group=$1
    shift
    local repos=()
    while [[ $# -gt 0 && $1 != "--" ]]; do
        repos+=("$1")
        shift
    done
    shift # consume --
    local paths=("$@")

    if [[ "$rebuild" == "true" ]]; then
        echo "[resolve] $group: rebuild=true requested" >&2
        printf 'need_%s=true\n' "$group" >> "$output_file"
        return 0
    fi

    local group_sha
    group_sha=$(git log --first-parent -n 1 --format=%H -- "${paths[@]}" || true)
    [[ -n "$group_sha" ]] || group_sha=$head_sha

    local resolved=()
    local pair key repo ref
    for pair in "${repos[@]}"; do
        key=${pair%%=*}
        repo=${pair#*=}
        if ref=$(resolve_one "$repo" "$group_sha"); then
            resolved+=("${key}=${ref}")
        else
            echo "[resolve] $group: missing $repo for sha ${group_sha:0:12}, will build" >&2
            printf 'need_%s=true\n' "$group" >> "$output_file"
            return 0
        fi
    done

    echo "[resolve] $group: reusing GHCR images from ${group_sha:0:12}" >&2
    printf 'need_%s=false\n' "$group" >> "$output_file"
    for pair in "${resolved[@]}"; do
        printf '%s\n' "$pair" >> "$output_file"
    done
}

resolve_group server \
    server=duxue-server \
    math=duxue-math \
    sandbox=duxue-html-sandbox \
    -- duxue-server .github/workflows/server-deploy.yml

resolve_group admin \
    admin=duxue-admin \
    executor=duxue-agent-executor \
    -- duxue-admin duxue-server/app duxue-server/agent_specs duxue-server/requirements.txt .github/workflows/admin-deploy.yml .github/workflows/admin-ci.yml

resolve_group web \
    web=duxue-guardian-web \
    -- duxue-web .github/workflows/guardian-web-ci.yml .github/workflows/guardian-web-deploy.yml
