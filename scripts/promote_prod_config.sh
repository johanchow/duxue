#!/usr/bin/env bash
# 一键将测试环境已验证的 Admin 配置晋升至正式环境（方案 A：四步安全编排）
#
# 执行顺序：
#   1. 从本机测试 Admin 导出指定 Release（或 --draft）并校验摘要
#   2. [可选 --wait-deploy] 等待 GitHub Actions 最新 Deploy Admin (main) 完成
#   3. 备份正式 Admin 数据库并验证归档可读（pg_restore --list）
#   4. 通过正式 Admin 容器 stage-promotion 写入并校验正式草稿（此时不切发布指针）
#   5. [可选 --wait-deploy] 等待 GitHub Actions 最新 Deploy Server (main) 完成
#   6. 通过正式 Admin 容器 activate-promotion 切换发布指针并核对在线实例 loaded 回执（失败自动回滚）
#
# 用法示例：
#   PROD_ECS_SSH=duxue@api.duxuelai.xyz bash scripts/promote_prod_config.sh --release R33 --wait-deploy
#   PROD_ECS_SSH=duxue@api.duxuelai.xyz bash scripts/promote_prod_config.sh --release R33
#   PROD_ECS_SSH=duxue@api.duxuelai.xyz bash scripts/promote_prod_config.sh --release R33 --stage-only

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
ADMIN_DIR="${REPO_ROOT}/duxue-admin"

RELEASE_REF=""
USE_DRAFT=0
REGION="cn"
WAIT_DEPLOY=0
STAGE_ONLY=0
REPLACE_DRAFT=0
MIN_INSTANCES="3"
WAIT_SECONDS="90"
ROLLBACK_ON_FAIL=1
SKIP_BACKUP=0
SSH_TARGET="${PROD_ECS_SSH:-}"
REMOTE_ADMIN_DIR="${PROD_ADMIN_DIR:-/home/duxue/duxue-admin}"
SSH_PORT="${PROD_ECS_PORT:-22}"
SSH_OPTS="${PROD_SSH_OPTS:--o StrictHostKeyChecking=accept-new}"

usage() {
  sed -n '2,18p' "$0"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --release)
      RELEASE_REF="$2"
      shift 2
      ;;
    --draft)
      USE_DRAFT=1
      shift
      ;;
    --region)
      REGION="$2"
      shift 2
      ;;
    --wait-deploy)
      WAIT_DEPLOY=1
      shift
      ;;
    --stage-only)
      STAGE_ONLY=1
      shift
      ;;
    --replace-draft)
      REPLACE_DRAFT=1
      shift
      ;;
    --min-instances)
      MIN_INSTANCES="$2"
      shift 2
      ;;
    --wait-seconds)
      WAIT_SECONDS="$2"
      shift 2
      ;;
    --no-rollback)
      ROLLBACK_ON_FAIL=0
      shift
      ;;
    --skip-backup)
      SKIP_BACKUP=1
      shift
      ;;
    --ssh-target)
      SSH_TARGET="$2"
      shift 2
      ;;
    --remote-admin-dir)
      REMOTE_ADMIN_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "❌ 未知参数：$1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ -z "${RELEASE_REF}" && "${USE_DRAFT}" -eq 0 ]]; then
  echo "❌ 请通过 --release R<序号>（或 --draft）指定要晋升的测试配置版本。" >&2
  exit 1
fi
if [[ -n "${RELEASE_REF}" && "${USE_DRAFT}" -eq 1 ]]; then
  echo "❌ --release 与 --draft 不能同时指定。" >&2
  exit 1
fi
if [[ -z "${SSH_TARGET}" ]]; then
  echo "❌ 请通过环境变量 PROD_ECS_SSH 或参数 --ssh-target 指定正式 ECS 地址（例如 duxue@api.duxuelai.xyz）。" >&2
  exit 1
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/duxue-promote.XXXXXX")"
SNAPSHOT_FILE="${TMP_DIR}/candidate.json"

cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

wait_github_workflow() {
  local workflow_file="$1"
  local label="$2"
  if ! command -v gh >/dev/null 2>&1; then
    echo "❌ 已开启 --wait-deploy，但本机未安装 gh CLI。" >&2
    exit 1
  fi
  echo "⏳ 检查 GitHub Actions [${label}] (${workflow_file}) 在 main 分支的最新运行..."
  local run_info
  run_info="$(gh run list --workflow "${workflow_file}" --branch main --limit 1 --json databaseId,status,conclusion,headSha --jq '.[0] | "\(.databaseId) \(.status) \(.conclusion // "") \(.headSha[0:7])"')"
  if [[ -z "${run_info}" || "${run_info}" == "   " ]]; then
    echo "⚠️ 未找到 ${workflow_file} 在 main 的运行记录，跳过等待。"
    return 0
  fi
  local run_id status conclusion sha
  read -r run_id status conclusion sha <<<"${run_info}"
  echo "   最新运行：#${run_id} (sha=${sha}, status=${status}, conclusion=${conclusion:-running})"
  if [[ "${status}" == "completed" ]]; then
    if [[ "${conclusion}" != "success" ]]; then
      echo "❌ ${label} (#${run_id}) 最新运行结果为 ${conclusion}，中止正式配置晋升！" >&2
      exit 1
    fi
    echo "✅ ${label} (#${run_id}) 已成功完成。"
    return 0
  fi
  echo "⏳ 等待 ${label} (#${run_id}) 完成..."
  gh run watch "${run_id}" --exit-status --interval 20
  echo "✅ ${label} (#${run_id}) 已完成。"
}

echo "📦 [1/6] 从本机测试 Admin 导出并校验目标配置..."
EXPORT_ARGS=("${SNAPSHOT_FILE}" "--region" "${REGION}")
if [[ "${USE_DRAFT}" -eq 1 ]]; then
  EXPORT_ARGS+=("--draft")
else
  EXPORT_ARGS+=("--release" "${RELEASE_REF}")
fi
(cd "${ADMIN_DIR}" && npm run --silent config:export -- "${EXPORT_ARGS[@]}")

DIGEST="$(node -e "const s = JSON.parse(require('fs').readFileSync(process.argv[1], 'utf8')); console.log(s.digest || '');" "${SNAPSHOT_FILE}")"
SOURCE_LABEL="$(node -e "const s = JSON.parse(require('fs').readFileSync(process.argv[1], 'utf8')); console.log(s.kind === 'draft' ? 'draft:rev' + s.revision : 'R' + s.sequence);" "${SNAPSHOT_FILE}")"
if [[ -z "${DIGEST}" ]]; then
  echo "❌ 导出快照缺少 digest。" >&2
  exit 1
fi
echo "✅ 已导出测试快照：source=${SOURCE_LABEL}, region=${REGION}, digest=${DIGEST}"

if [[ "${WAIT_DEPLOY}" -eq 1 ]]; then
  echo "🔎 [2/6] 确认正式 Admin 与 Executor 已升级到最新 main..."
  wait_github_workflow "admin-deploy.yml" "Deploy Admin"
else
  echo "⏭️ [2/6] 跳过等待 Deploy Admin（未传 --wait-deploy）。"
fi

if [[ "${SKIP_BACKUP}" -eq 0 ]]; then
  echo "💾 [3/6] 备份正式 Admin 数据库并校验归档..."
  # shellcheck disable=SC2086
  ssh ${SSH_OPTS} -p "${SSH_PORT}" "${SSH_TARGET}" \
    "set -euo pipefail
     cd '${REMOTE_ADMIN_DIR}'
     mkdir -p backups
     set -a && . ./.env.prod && set +a
     BACKUP_FILE=\"backups/admin-prod-\$(date -u +%Y%m%dT%H%M%SZ).dump\"
     if command -v pg_dump >/dev/null 2>&1 && command -v pg_restore >/dev/null 2>&1; then
       pg_dump -Fc -f \"\${BACKUP_FILE}\" \"\${ADMIN_DATABASE_URL}\"
       pg_restore --list \"\${BACKUP_FILE}\" >/dev/null
     else
       docker run --rm --network host -v \"\$(pwd)/backups:/backups\" -e \"PGURL=\${ADMIN_DATABASE_URL}\" postgres:16-alpine \
         sh -ec 'pg_dump -Fc -f \"/backups/\$(basename \"\$1\")\" \"\$PGURL\" && pg_restore --list \"/backups/\$(basename \"\$1\")\" >/dev/null' -- \"\${BACKUP_FILE}\"
     fi
     chmod 600 \"\${BACKUP_FILE}\"
     echo \"backup_ok=\${BACKUP_FILE}\""
  echo "✅ 正式 Admin 数据库备份并校验通过。"
else
  echo "⚠️ [3/6] 已跳过正式库备份（--skip-backup）。"
fi

echo "🧪 [4/6] 导入并校验正式草稿（正式发布指针保持不变）..."
STAGE_FLAGS="--region ${REGION}"
if [[ "${REPLACE_DRAFT}" -eq 1 ]]; then
  STAGE_FLAGS="${STAGE_FLAGS} --replace-draft"
fi
# shellcheck disable=SC2086
STAGE_OUT="$(ssh ${SSH_OPTS} -p "${SSH_PORT}" "${SSH_TARGET}" \
  "set -euo pipefail
   cd '${REMOTE_ADMIN_DIR}'
   set -a && . ./images.env && set +a
   docker compose --env-file .env.prod -f docker-compose.yml run --rm --no-deps -T admin \
     node ops/setup.cjs stage-promotion - ${STAGE_FLAGS}" < "${SNAPSHOT_FILE}")"
echo "   stage 结果：${STAGE_OUT}"

STAGE_STATUS="$(node -e "const r = JSON.parse(process.argv[1]); console.log(r.status || '');" "${STAGE_OUT}")"
if [[ "${STAGE_STATUS}" == "already_active" ]]; then
  echo "✅ 正式环境 (${REGION}) 当前已是目标摘要 ${DIGEST}，无需切换指针。"
  exit 0
fi

if [[ "${STAGE_ONLY}" -eq 1 ]]; then
  echo "🛑 已按 --stage-only 停止：正式草稿已导入并校验通过，正式发布指针未切换。"
  exit 0
fi

if [[ "${WAIT_DEPLOY}" -eq 1 ]]; then
  echo "🔎 [5/6] 等待正式新版 Server 部署上线后再切换发布指针..."
  wait_github_workflow "server-deploy.yml" "Deploy Server"
else
  echo "⏭️ [5/6] 跳过等待 Deploy Server（未传 --wait-deploy）。"
fi

echo "🚀 [6/6] 切换正式发布指针并核对在线实例加载回执..."
ACTIVATE_FLAGS="--digest ${DIGEST} --region ${REGION} --wait-seconds ${WAIT_SECONDS} --min-instances ${MIN_INSTANCES}"
if [[ "${ROLLBACK_ON_FAIL}" -eq 1 ]]; then
  ACTIVATE_FLAGS="${ACTIVATE_FLAGS} --rollback-on-fail"
fi
# shellcheck disable=SC2086
ACTIVATE_OUT="$(ssh ${SSH_OPTS} -p "${SSH_PORT}" "${SSH_TARGET}" \
  "set -euo pipefail
   cd '${REMOTE_ADMIN_DIR}'
   set -a && . ./images.env && set +a
   docker compose --env-file .env.prod -f docker-compose.yml run --rm --no-deps -T admin \
     node ops/setup.cjs activate-promotion ${ACTIVATE_FLAGS}")"
echo "   activate 结果：${ACTIVATE_OUT}"
echo "🎉 正式配置晋升与实例回执核验全部通过！(region=${REGION}, digest=${DIGEST})"
