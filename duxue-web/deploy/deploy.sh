#!/bin/sh
set -eu

root=$1
release=$2
image=$3
active=$root/current

exec 9>"$root/deploy.lock"
flock -x 9

compose() {
    directory=$1
    shift
    if [ -f "$root/web.env" ]; then
        docker compose --project-name duxue-guardian-web \
            --env-file "$root/web.env" --env-file "$directory/image.env" \
            -f "$directory/docker-compose.yml" "$@"
    else
        docker compose --project-name duxue-guardian-web \
            --env-file "$directory/image.env" -f "$directory/docker-compose.yml" "$@"
    fi
}

previous=$(readlink "$active" || true)
printf 'GUARDIAN_WEB_IMAGE=%s\n' "$image" > "$release/image.env"
compose "$release" pull

web_host=${GUARDIAN_WEB_HOST:-create.duxuelai.xyz}
if [ -f "$root/web.env" ]; then
    configured_host=$(sed -n 's/^GUARDIAN_WEB_HOST=//p' "$root/web.env" | tail -n 1)
    if [ -n "$configured_host" ]; then
        web_host=$configured_host
    fi
fi

if compose "$release" up -d --no-build --wait --wait-timeout 100 &&
    curl --fail --silent --show-error --retry 3 --retry-delay 2 --retry-connrefused \
        --max-time 10 --resolve "${web_host}:443:127.0.0.1" \
        "https://${web_host}/" -o /dev/null; then
    ln -sfn "$release" "$active.next"
    mv -Tf "$active.next" "$active"

    # Leave the current and previous images on ECS for rollback.
    previous_image=
    if [ -n "$previous" ]; then
        previous_image=$(sed -n 's/^GUARDIAN_WEB_IMAGE=//p' "$previous/image.env")
    fi
    if [ "$previous_image" != "$image" ]; then
        repository=${image%@*}
        docker image ls --digests --format '{{.Repository}}@{{.Digest}}' "$repository" |
            while read -r candidate; do
                case "$candidate" in
                    "$repository"@sha256:*)
                        if [ "$candidate" != "$image" ] && [ "$candidate" != "$previous_image" ]; then
                            docker image rm "$candidate" || true
                        fi
                        ;;
                esac
            done
    fi
elif [ -n "$previous" ]; then
    echo 'Guardian Web health check failed. Restoring previous release.' >&2
    compose "$previous" up -d --no-build --wait --wait-timeout 100
    exit 1
else
    echo 'Guardian Web health check failed on the first release.' >&2
    compose "$release" down
    exit 1
fi
