#!/usr/bin/env bash
# 手动触发 Jenkins CD 作业（对外 HTTP 接口）。
# 用法：
#   JENKINS_API_TOKEN=<api token> bash deploy/jenkins/trigger-cd.sh deploy [version|latest]
#   JENKINS_API_TOKEN=<api token> bash deploy/jenkins/trigger-cd.sh rollback [version|留空=上一版]
# 环境变量：
#   JENKINS_URL        默认 http://127.0.0.1:18090
#   JENKINS_USER       默认 admin
#   JENKINS_API_TOKEN  Jenkins 用户的 API Token（个人设置 → API Token 生成）
#
# 说明：接口只负责排队触发 agent-whp-cd 构建；作业仍会停在 Manual Approval，
#       需管理员在 Jenkins 页面点击「确认并继续」后才会修改 GitOps 仓库并同步 Argo CD。
set -euo pipefail

JENKINS_URL="${JENKINS_URL:-http://127.0.0.1:18090}"
JENKINS_USER="${JENKINS_USER:-admin}"
: "${JENKINS_API_TOKEN:?请设置 JENKINS_API_TOKEN（Jenkins 用户 API Token）}"

ACTION="${1:-deploy}"
VERSION="${2:-}"

case "$ACTION" in
  deploy)
    VERSION="${VERSION:-latest}"
    QUERY="ACTION=deploy&VERSION=${VERSION}"
    ;;
  rollback)
    QUERY="ACTION=rollback&ROLLBACK_VERSION=${VERSION}"
    ;;
  *)
    echo "用法: $0 <deploy|rollback> [version]" >&2
    exit 1
    ;;
esac

echo "触发 Jenkins CD: ACTION=$ACTION VERSION=${VERSION:-<上一版>}"
curl -sS -D - -o /dev/null \
  -u "${JENKINS_USER}:${JENKINS_API_TOKEN}" \
  -X POST "${JENKINS_URL}/job/agent-whp-cd/buildWithParameters?${QUERY}" \
  | grep -E '^HTTP/|^Location:' || true
echo "查看进度: ${JENKINS_URL}/job/agent-whp-cd/lastBuild/console"
echo "人工确认入口: ${JENKINS_URL}/job/agent-whp-cd/lastBuild/input/"
