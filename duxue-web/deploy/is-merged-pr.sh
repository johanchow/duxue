#!/bin/sh
set -eu
jq --exit-status --arg revision "$1" '
    any(.[]; .base.ref == "main" and .merge_commit_sha == $revision and .merged_at != null)
' >/dev/null
