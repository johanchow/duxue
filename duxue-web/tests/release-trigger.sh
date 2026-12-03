#!/usr/bin/env bash
set -euo pipefail

predicate=$(cd "$(dirname "$0")/../deploy" && pwd)/is-merged-pr.sh
revision=6666666666666666666666666666666666666666

printf '[{"base":{"ref":"main"},"merge_commit_sha":"%s","merged_at":"2026-12-03T03:27:29Z"}]\n' "$revision" |
    sh "$predicate" "$revision"

for response in \
    '[]' \
    '[{"base":{"ref":"main"},"merge_commit_sha":"6666666666666666666666666666666666666666","merged_at":null}]' \
    '[{"base":{"ref":"release"},"merge_commit_sha":"6666666666666666666666666666666666666666","merged_at":"2026-12-03T03:27:29Z"}]' \
    '[{"base":{"ref":"main"},"merge_commit_sha":"7777777777777777777777777777777777777777","merged_at":"2026-12-03T03:27:29Z"}]'; do
    if printf '%s\n' "$response" | sh "$predicate" "$revision"; then
        echo "An unrelated push was accepted: $response" >&2
        exit 1
    fi
done
