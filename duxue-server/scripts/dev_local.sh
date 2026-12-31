#!/usr/bin/env bash
# 一键启动本地调试环境：本地测试 Redis + Alembic 迁移检查 + FastAPI (Uvicorn) + Celery Workers + Agent 派发调度
# 用法：
#   bash scripts/dev_local.sh                      # 完整启动本地调试环境
#   bash scripts/dev_local.sh --port 8021          # 指定 API 端口
#   bash scripts/dev_local.sh --workers-only       # 仅启动 Celery workers (celery + solving) + beat
#   bash scripts/dev_local.sh --no-reload          # 关闭热重载
#   bash scripts/dev_local.sh --skip-solving       # 跳过 solving 队列 Worker
#   bash scripts/dev_local.sh --skip-redis         # 跳过自动检查/启动本地测试 Redis
#   bash scripts/dev_local.sh --skip-migrate-check # 跳过 Alembic 迁移版本检查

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
SKIP_REDIS=0
SKIP_MIGRATE_CHECK=0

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
    --skip-redis)
      SKIP_REDIS=1
      shift
      ;;
    --skip-migrate-check)
      SKIP_MIGRATE_CHECK=1
      shift
      ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "${SKIP_REDIS}" -eq 0 ]]; then
  echo "🔄 [redis] 检查/启动本地测试 Redis (127.0.0.1:16380)..."
  "${VENV_PY}" scripts/start_local_redis.py
  echo "✅ [redis] 本地测试 Redis 已就绪。"
fi

if [[ "${SKIP_MIGRATE_CHECK}" -eq 0 ]]; then
  echo "🔍 [alembic] 检查数据库迁移状态..."
  if ! "${VENV_PY}" -m alembic current --check-heads >/dev/null 2>&1; then
    echo "❌ 数据库尚未升级到最新迁移，请先执行：" >&2
    echo "   .venv/bin/alembic upgrade head" >&2
    echo "   （如需临时跳过检查，可追加 --skip-migrate-check）" >&2
    exit 1
  fi
  echo "✅ [alembic] 数据库已是最新迁移。"
fi

PIDS=()
NAMES=()
WORKER_PIDS=()
WORKER_NAMES=()
CLEANED_UP=0

cleanup() {
  if [[ "${CLEANED_UP}" -eq 1 ]]; then
    return
  fi
  CLEANED_UP=1
  echo ""
  echo "⏹ 正在停止本地调试服务..."
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      pkill -P "${pid}" 2>/dev/null || true
      kill "${pid}" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
  echo "✅ 全部子进程已退出。"
}

trap 'cleanup; exit 0' INT TERM
trap cleanup EXIT

export MATH_ENGINE_MODE="${MATH_ENGINE_MODE:-subprocess}"

run_celery_worker() {
  local queue="$1"
  local nodename="$2"
  local label="$3"
  local cmd="${VENV_PY} -m celery -A app.workers.celery_tasks worker -Q ${queue} --pool=solo -n ${nodename} -l info"
  if [[ -n "${RELOAD_FLAG}" ]]; then
    "${VENV_PY}" -m watchfiles --filter python --sigkill-timeout 15 "${cmd}" app &
  else
    # shellcheck disable=SC2086
    ${cmd} &
  fi
  local pid="$!"
  PIDS+=("${pid}")
  NAMES+=("${label}")
  WORKER_PIDS+=("${pid}")
  WORKER_NAMES+=("${label}")
}

worker_alive() {
  local pid="$1"
  if ! kill -0 "${pid}" 2>/dev/null; then
    return 1
  fi
  if [[ -n "${RELOAD_FLAG}" ]]; then
    pgrep -P "${pid}" >/dev/null 2>&1
    return $?
  fi
  return 0
}

check_all_alive() {
  local i
  for i in "${!PIDS[@]}"; do
    if ! kill -0 "${PIDS[$i]}" 2>/dev/null; then
      echo "❌ [${NAMES[$i]}] 进程已异常退出 (pid=${PIDS[$i]})，停止其余服务。" >&2
      return 1
    fi
  done
  return 0
}

verify_startup() {
  local deadline=$((SECONDS + 25))
  local api_ready=0
  if [[ "${WORKERS_ONLY}" -eq 1 ]]; then
    api_ready=1
  fi

  # 等待 API 就绪（若启用），同时监测关键进程不提前退出
  while [[ "${SECONDS}" -lt "${deadline}" ]]; do
    check_all_alive || return 1
    if [[ "${api_ready}" -eq 0 ]]; then
      if curl -fsS --max-time 2 "http://127.0.0.1:${PORT}/readyz" >/dev/null 2>&1; then
        api_ready=1
        break
      fi
    else
      sleep 3
      break
    fi
    sleep 1
  done

  if [[ "${api_ready}" -eq 0 ]]; then
    echo "❌ [api] 25s 内未通过 http://127.0.0.1:${PORT}/readyz 就绪检查。" >&2
    return 1
  fi

  # 再确认 Celery Worker 子进程没有在 ready 后立刻崩溃（如 Redis ACL 拒绝）
  sleep 2
  check_all_alive || return 1
  local i
  for i in "${!WORKER_PIDS[@]}"; do
    if ! worker_alive "${WORKER_PIDS[$i]}"; then
      echo "❌ [${WORKER_NAMES[$i]}] Worker 在启动后已退出，请检查上方日志（常见原因：Redis 权限或依赖初始化失败）。" >&2
      return 1
    fi
  done
  return 0
}

echo "🚀 [celery-default] 启动默认队列 Worker (-Q celery${RELOAD_FLAG:+, auto-reload})..."
run_celery_worker "celery" "local-default@%h" "celery-default"

if [[ "${SKIP_SOLVING}" -eq 0 ]]; then
  echo "🚀 [celery-solving] 启动求解队列 Worker (-Q solving, MATH_ENGINE_MODE=${MATH_ENGINE_MODE}${RELOAD_FLAG:+, auto-reload})..."
  run_celery_worker "solving" "local-solving@%h" "celery-solving"
fi

echo "🚀 [dev-beat] 启动课件和解题派发调度..."
if [[ "${SKIP_SOLVING}" -eq 0 ]]; then
  "${VENV_PY}" -m scripts.dev_agent_beat &
else
  "${VENV_PY}" -m scripts.dev_agent_beat --skip-solving &
fi
PIDS+=("$!")
NAMES+=("dev-beat")

if [[ "${WORKERS_ONLY}" -eq 0 ]]; then
  echo "🚀 [api] 启动 FastAPI Uvicorn (${HOST}:${PORT} ${RELOAD_FLAG})..."
  # shellcheck disable=SC2086
  "${VENV_PY}" -m uvicorn app.bootstrap.app:app ${RELOAD_FLAG} --host "${HOST}" --port "${PORT}" &
  PIDS+=("$!")
  NAMES+=("api")
fi

if ! verify_startup; then
  exit 1
fi

echo "✅ 本地调试服务已全部就绪（按 Ctrl+C 一键全部停止）。"
while true; do
  check_all_alive || exit 1
  sleep 2
done
