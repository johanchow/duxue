#!/usr/bin/env bash
# Run each case in a separate CLI process so a failed case cannot stop the suite.
set -eu
cd "$(dirname "$0")/../../.."
search=0
options=()
while (( $# )); do
  case "$1" in
    --snapshot) options+=(--snapshot "${2:?missing snapshot path}"); shift 2 ;;
    --allow-search) search=1; options+=(--allow-search); shift ;;
    *) echo "usage: bash evals/local/loop/run.sh [--snapshot path] [--allow-search]" >&2; exit 2 ;;
  esac
done
failed=0
for file in evals/local/loop/*.json; do
  name="$(basename "$file" .json)"
  role=ward
  case "$name" in
    search) (( search )) || { echo "SKIP search (requires --allow-search)" >&2; continue; }; role=teacher ;;
    calculate|crop|teacher|lesson_pack|parametric_diagram|adult_complex) role=teacher ;;
  esac
  echo "RUN $role $name" >&2
  if ! .venv/bin/python -m app.agent_specs.debug_unit loop "$role" "$file" ${options[@]+"${options[@]}"}; then
    echo "FAIL $name" >&2
    failed=1
  fi
done
exit "$failed"
