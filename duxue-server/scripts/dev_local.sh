#!/usr/bin/env bash
# 一键启动本地调试环境：FastAPI (Uvicorn) + Celery Default Worker (celery) + Celery Solving Worker (solving)
# 用法：
#   bash scripts/dev_local.sh                # 启动 API (8000) + celery + solving 全部服务
#   bash scripts/dev_local.sh --port 8021    # 指定 API 端口
#   bash scripts/dev_local.sh --workers-only # 仅启动 Celery workers (celery + solving)
#   bash scripts/dev_local.sh --no-reload    # 关闭 uvicorn --reload

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${SERVER_DIR}"

VENV_PY="${SERVER_DIR}/.venv/bin/python"

if [[ ! -x "${VENV_PY}" ]]; then
  echo "❌ 未找到 ${SERVER_DIR}/.venv，请先初始化虚拟环境。" >&2
  exit 1
fi

PORT="${PORT:-8000}"
HOST="${HOST:-0.0.0.0}"
RELOAD_FLAG="--reload --reload-dir app"
WORKERS_ONLY=0
SKIP_SOLVING=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      PORT="$2"
      shift 2
      ;;
    --host)
      HOST="$2"
      shift 2
      ;;
    --no-reload)
      RELOAD_FLAG=""
      shift
      ;;
    --workers-only)
      WORKERS_ONLY=1
      shift
      ;;
    --skip-solving)
      SKIP_SOLVING=1
      shift
      ;;
    -h|--help)
      sed -n '2,8p' "$0"
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
done

PIDS=()

cleanup() {
  echo ""
  echo "⏹ 正在停止本地调试服务..."
  for pid in "${PIDS[@]:-}"; do
    if kill -0 "${pid}" 2>/dev/null; then
      pkill -P "${pid}" 2>/dev/null || true
      kill "${pid}" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
  echo "✅ 全部子进程已退出。"
}

trap cleanup INT TERM EXIT

export MATH_ENGINE_MODE="${MATH_ENGINE_MODE:-subprocess}"

run_celery_worker() {
  local queue="$1"
  local nodename="$2"
  local cmd="${VENV_PY} -m celery -A app.workers.celery_tasks worker -Q ${queue} --pool=solo -n ${nodename} -l info"
  if [[ -n "${RELOAD_FLAG}" ]]; then
    "${VENV_PY}" -m watchfiles --filter python --sigkill-timeout 15 "${cmd}" app &
  else
    # shellcheck disable=SC2086
    ${cmd} &
  fi
  PIDS+=("$!")
}

echo "🚀 [celery-default] 启动默认队列 Worker (-Q celery${RELOAD_FLAG:+, auto-reload})..."
run_celery_worker "celery" "local-default@%h"

if [[ "${SKIP_SOLVING}" -eq 0 ]]; then
  echo "🚀 [celery-solving] 启动求解队列 Worker (-Q solving, MATH_ENGINE_MODE=${MATH_ENGINE_MODE}${RELOAD_FLAG:+, auto-reload})..."
  run_celery_worker "solving" "local-solving@%h"
fi

echo "启动课件和解题派发调度..."
if [[ "${SKIP_SOLVING}" -eq 0 ]]; then
  "${VENV_PY}" -m scripts.dev_agent_beat &
else
  "${VENV_PY}" -m scripts.dev_agent_beat --skip-solving &
fi
PIDS+=("$!")

if [[ "${WORKERS_ONLY}" -eq 0 ]]; then
  echo "🚀 [api] 启动 FastAPI Uvicorn (${HOST}:${PORT} ${RELOAD_FLAG})..."
  # shellcheck disable=SC2086
  "${VENV_PY}" -m uvicorn app.bootstrap.app:app ${RELOAD_FLAG} --host "${HOST}" --port "${PORT}" &
  PIDS+=("$!")
fi

echo "✅ 本地调试服务已启动（按 Ctrl+C 一键全部停止）。"
wait
