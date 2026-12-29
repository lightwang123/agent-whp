#!/usr/bin/env bash
# 在 Jenkins 容器内执行：把 Jenkins 构建的 agent-whp 镜像按版本号更新到 Argo CD（GitOps），或回滚到上一版。
#
# 依赖：Jenkins 容器内 docker CLI + /var/run/docker.sock、git、curl、jq（/var/jenkins_home/bin/jq）
# 环境变量（由 Jenkins 作业提供）：
#   ACTION            deploy | rollback
#   VERSION           deploy 用：latest（自动取最新 agent-whp:ci-N）| ci-N | agent-whp:ci-N
#   ROLLBACK_VERSION  rollback 用：留空则从 GitOps 仓库历史中自动找上一版镜像
#   ARGOCD_URL / ARGOCD_APP / ARGOCD_USER / ARGOCD_PASSWORD
#   GITOPS_HOST_DIR   宿主机上的 GitOps 仓库目录（通过辅助容器挂载到 /gitops）
#   K8S_NODE          kind 节点容器名（用于 ctr images import）
#   HEALTH_URL        发布后的服务健康检查地址（NodePort）
#   WORKSPACE         Jenkins 工作区（读取同仓库的 gitops-update.sh，并写入 cd-result.env）
set -euo pipefail

ACTION="${ACTION:-deploy}"
ARGOCD_URL="${ARGOCD_URL:-http://host.docker.internal:18080}"
ARGOCD_USER="${ARGOCD_USER:-admin}"
ARGOCD_APP="${ARGOCD_APP:-agent-whp}"
ARGOCD_PASSWORD="${ARGOCD_PASSWORD:-}"
GITOPS_HOST_DIR="${GITOPS_HOST_DIR:-C:\\agent-whp-gitops}"
K8S_NODE="${K8S_NODE:-argocd-demo-control-plane}"
HEALTH_URL="${HEALTH_URL:-http://host.docker.internal:18081/api/health}"
JQ="${JQ:-/var/jenkins_home/bin/jq}"
WORKSPACE="${WORKSPACE:-$(pwd)}"
RESULT_FILE="${RESULT_FILE:-$WORKSPACE/cd-result.env}"

# 兼容旧参数名 IMAGE_TAG / ROLLBACK_TAG
REQUESTED_VERSION="${VERSION:-${IMAGE_TAG:-latest}}"
REQUESTED_ROLLBACK_VERSION="${ROLLBACK_VERSION:-${ROLLBACK_TAG:-}}"

die() { echo "ERROR: $*" >&2; exit 1; }
log() { echo "==> $*"; }

[ -n "$ARGOCD_PASSWORD" ] || die "缺少 ARGOCD_PASSWORD（请在 Jenkins 凭据中配置 argocd-admin-password）"
if command -v "$JQ" >/dev/null 2>&1; then
  :
elif command -v jq >/dev/null 2>&1; then
  JQ="$(command -v jq)"
else
  die "找不到 jq（期望 $JQ）"
fi

case "$ACTION" in
  deploy|rollback) ;;
  *) die "ACTION 只能是 deploy 或 rollback，当前值: $ACTION" ;;
esac

resolve_image() {
  local raw="${1:-}" tag
  case "$raw" in
    ""|latest)
      # 优先取最高语义化版本 tag（如 v1.2.0）；没有时回退到旧的 ci-<构建号> 镜像
      tag="$(docker images --format '{{.Tag}}' agent-whp | grep -E '^v[0-9]+\.[0-9]+' | sort -V | tail -n 1)"
      if [ -z "$tag" ]; then
        tag="$(docker images --format '{{.Tag}}' agent-whp \
          | grep -E '^ci-[0-9]+$' \
          | awk -F- '{print $2 "\t" $0}' \
          | sort -n \
          | tail -n 1 | cut -f2)"
      fi
      [ -n "$tag" ] || die "Docker 主机上没有找到 agent-whp 的版本镜像（v* 或 ci-*），请先运行 agent-whp-ci 构建"
      echo "agent-whp:${tag}"
      ;;
    agent-whp:*) echo "$raw" ;;
    *) echo "agent-whp:${raw}" ;;
  esac
}

# 所有 agent-whp 版本镜像（v* 或 ci-N）的版本→代码 commit 映射（来自镜像 org.opencontainers.image.revision 标签）
build_revision_map() {
  local map="" tag img rev
  for tag in $(docker images --format '{{.Tag}}' agent-whp | sort -u); do
    case "$tag" in
      ci-[0-9]*|v[0-9]*) ;;
      *) continue ;;
    esac
    img="agent-whp:${tag}"
    rev="$(docker image inspect "$img" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' 2>/dev/null || true)"
    case "$rev" in ""|"<no value>") continue ;; esac
    if [ -z "$map" ]; then map="${tag}=${rev}"; else map="${map};${tag}=${rev}"; fi
  done
  echo "$map"
}

load_image_to_kind() {
  local img="$1" node_images
  node_images="$(docker exec "$K8S_NODE" ctr -n k8s.io images ls -q 2>/dev/null || true)"
  case "$node_images" in
    *"$img"*) ;;
    *)
      if docker image inspect "$img" >/dev/null 2>&1; then
        log "将镜像 $img 载入 kind 节点 $K8S_NODE ..."
        docker save "$img" | docker exec -i "$K8S_NODE" ctr -n k8s.io images import - 2>&1 | tail -n 3
        node_images="$(docker exec "$K8S_NODE" ctr -n k8s.io images ls -q 2>/dev/null || true)"
      else
        die "镜像 $img 不在 Docker 主机，也不在 kind 节点 $K8S_NODE 中"
      fi
      ;;
  esac
  case "$node_images" in
    *"$img"*) ;;
    *) die "镜像 $img 载入 kind 节点后仍未找到" ;;
  esac
}

TARGET_IMAGE=""
if [ "$ACTION" = "deploy" ]; then
  TARGET_IMAGE="$(resolve_image "$REQUESTED_VERSION")"
  if ! docker image inspect "$TARGET_IMAGE" >/dev/null 2>&1; then
    die "Docker 主机上没有镜像 $TARGET_IMAGE；可用镜像: $(docker images --format '{{.Repository}}:{{.Tag}}' agent-whp | tr '\n' ' ')"
  fi
elif [ -n "$REQUESTED_ROLLBACK_VERSION" ]; then
  TARGET_IMAGE="$(resolve_image "$REQUESTED_ROLLBACK_VERSION")"
fi

log "ACTION=$ACTION TARGET_IMAGE=${TARGET_IMAGE:-<从 GitOps 历史自动选择>}"

UPDATE_SCRIPT="$WORKSPACE/deploy/jenkins/gitops-update.sh"
[ -f "$UPDATE_SCRIPT" ] || die "找不到 $UPDATE_SCRIPT"

IMAGE_REVISIONS="$(build_revision_map)"
log "更新 GitOps 仓库（宿主机目录 $GITOPS_HOST_DIR）..."
set +e
UPDATE_OUT="$(docker run --rm -i \
  -v "${GITOPS_HOST_DIR}:/gitops" \
  -e ACTION="$ACTION" \
  -e TARGET_IMAGE="$TARGET_IMAGE" \
  -e BUILD_NUMBER="${BUILD_NUMBER:-manual}" \
  -e IMAGE_REVISIONS="$IMAGE_REVISIONS" \
  --entrypoint sh alpine/git -s < "$UPDATE_SCRIPT" 2>&1)"
UPDATE_RC=$?
set -e
printf '%s\n' "$UPDATE_OUT"
[ "$UPDATE_RC" -eq 0 ] || die "GitOps 仓库更新失败（rc=$UPDATE_RC）"

GITOPS_COMMIT="$(printf '%s\n' "$UPDATE_OUT" | sed -n 's/^GITOPS_COMMIT=//p' | tail -n 1)"
GITOPS_CHANGED="$(printf '%s\n' "$UPDATE_OUT" | sed -n 's/^GITOPS_CHANGED=//p' | tail -n 1)"
GITOPS_TARGET_IMAGE="$(printf '%s\n' "$UPDATE_OUT" | sed -n 's/^GITOPS_TARGET_IMAGE=//p' | tail -n 1)"
TARGET_IMAGE="${GITOPS_TARGET_IMAGE:-$TARGET_IMAGE}"
TARGET_VERSION="${TARGET_IMAGE#agent-whp:}"
APP_REVISION="$(printf '%s\n' "$UPDATE_OUT" | sed -n 's/^GITOPS_APP_REVISION=//p' | tail -n 1)"
[ -n "$GITOPS_COMMIT" ] || die "未能解析 GitOps 提交 SHA"
log "GitOps commit=$GITOPS_COMMIT changed=${GITOPS_CHANGED:-?} version=$TARGET_VERSION image=$TARGET_IMAGE"
if [ "${GITOPS_CHANGED:-0}" = "0" ]; then
  log "目标版本 $TARGET_VERSION 与 GitOps 当前版本一致：不会产生新提交或滚动更新，仅刷新 Argo CD Application 并同步状态"
fi

load_image_to_kind "$TARGET_IMAGE"

# ---------------------------------------------------------------- Argo CD
login_body="$("$JQ" -n --arg u "$ARGOCD_USER" --arg p "$ARGOCD_PASSWORD" '{username:$u,password:$p}')"
TOKEN="$(curl -fsS -X POST "$ARGOCD_URL/api/v1/session" \
  -H 'Content-Type: application/json' -d "$login_body" | "$JQ" -r '.token // empty')"
[ -n "$TOKEN" ] || die "Argo CD 登录失败（$ARGOCD_URL）"

get_app() {
  curl -fsS -H "Authorization: Bearer $TOKEN" "$ARGOCD_URL/api/v1/applications/$ARGOCD_APP"
}

log "更新 Argo CD Application 版本信息（targetRevision=$TARGET_VERSION）..."
app_json="$(get_app)"
app_payload="$(printf '%s' "$app_json" | "$JQ" \
  --arg ver "$TARGET_VERSION" \
  --arg img "$TARGET_IMAGE" \
  --arg apprev "${APP_REVISION:-unknown}" \
  --arg gcommit "$GITOPS_COMMIT" \
  '{
     metadata: {
       name: .metadata.name,
       namespace: .metadata.namespace,
       resourceVersion: .metadata.resourceVersion,
       labels: ((.metadata.labels // {}) + {"app.kubernetes.io/version": $ver}),
       annotations: ((.metadata.annotations // {}) + {
         "agent-whp/version": $ver,
         "agent-whp/image": $img,
         "agent-whp/app-commit": $apprev,
         "agent-whp/gitops-commit": $gcommit
       })
     },
     spec: (.spec + {
       source: (.spec.source + {targetRevision: $ver}),
       info: [
         {name: "service-version", value: $ver},
         {name: "image", value: $img},
         {name: "app-commit", value: $apprev},
         {name: "gitops-commit", value: $gcommit}
       ]
     })
   }')"
put_resp="$(mktemp)"
put_code="$(curl -s -o "$put_resp" -w '%{http_code}' -X PUT \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "$app_payload" "$ARGOCD_URL/api/v1/applications/$ARGOCD_APP")"
echo "==> update application HTTP=$put_code $(head -c 200 "$put_resp" | tr '\n' ' ')"
rm -f "$put_resp"
[ "$put_code" = "200" ] || die "更新 Argo CD Application 失败（HTTP $put_code）"

log "刷新 Argo CD 仓库缓存 ..."
curl -s -o /dev/null -H "Authorization: Bearer $TOKEN" \
  "$ARGOCD_URL/api/v1/applications/$ARGOCD_APP?refresh=normal" || true
sleep 3

sync_body="$("$JQ" -n '{prune:true}')"
for attempt in 1 2 3; do
  sync_resp="$(mktemp)"
  sync_code="$(curl -s -o "$sync_resp" -w '%{http_code}' -X POST \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    -d "$sync_body" "$ARGOCD_URL/api/v1/applications/$ARGOCD_APP/sync")"
  echo "==> sync API attempt=$attempt HTTP=$sync_code $(head -c 300 "$sync_resp" | tr '\n' ' ')"
  rm -f "$sync_resp"
  [ "$sync_code" = "200" ] && break
  sleep 3
done

wait_for_argo() {
  local i app sync health revision op_phase op_rev
  for i in $(seq 1 80); do
    app="$(get_app 2>/dev/null || true)"
    if [ -n "$app" ]; then
      sync="$(printf '%s' "$app" | "$JQ" -r '.status.sync.status // ""')"
      health="$(printf '%s' "$app" | "$JQ" -r '.status.health.status // ""')"
      revision="$(printf '%s' "$app" | "$JQ" -r '.status.sync.revision // ""')"
      op_phase="$(printf '%s' "$app" | "$JQ" -r '.status.operationState.phase // ""')"
      op_rev="$(printf '%s' "$app" | "$JQ" -r '.status.operationState.operation.sync.revision // ""')"
      echo "[$i/80] sync=$sync health=$health revision=${revision:0:8} op=${op_phase:-none} op_rev=${op_rev:0:8}"
      if [ "$revision" = "$GITOPS_COMMIT" ] && [ "$sync" = "Synced" ] && [ "$health" = "Healthy" ]; then
        if [ "$op_phase" = "Succeeded" ] && { [ -z "$op_rev" ] || [ "$op_rev" = "$GITOPS_COMMIT" ]; }; then
          log "Argo CD 已同步到 ${GITOPS_COMMIT:0:8} 且应用 Healthy"
          return 0
        fi
      fi
    fi
    sleep 4
  done
  echo "--- 最后一次 Argo CD 应用状态 ---"
  get_app 2>/dev/null | "$JQ" '{sync:.status.sync.status,health:.status.health.status,revision:.status.sync.revision,operationPhase:.status.operationState.phase,operationMessage:.status.operationState.message}' || true
  die "等待 Argo CD 同步/健康超时（期望 revision=${GITOPS_COMMIT:0:8}）"
}

wait_for_argo

log "检查服务健康接口 $HEALTH_URL ..."
for i in $(seq 1 60); do
  if health_out="$(curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null)"; then
    log "服务健康检查通过：$health_out"
    mkdir -p "$(dirname "$RESULT_FILE")"
    cat > "$RESULT_FILE" <<EOF
ACTION=$ACTION
VERSION=$TARGET_VERSION
IMAGE=$TARGET_IMAGE
GITOPS_COMMIT=$GITOPS_COMMIT
APP_REVISION=${APP_REVISION:-unknown}
EOF
    echo "========== 完成 =========="
    echo "ACTION=$ACTION"
    echo "VERSION=$TARGET_VERSION"
    echo "IMAGE=$TARGET_IMAGE"
    echo "GIT_COMMIT=$GITOPS_COMMIT"
    echo "APP_REVISION=${APP_REVISION:-unknown}"
    exit 0
  fi
  echo "等待服务上线 [$i/60] ..."
  sleep 3
done
die "服务健康检查超时：$HEALTH_URL"
