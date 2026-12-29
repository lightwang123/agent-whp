#!/bin/sh
# 在 alpine/git 辅助容器内执行（/gitops 挂载宿主机上的 GitOps 仓库目录）。
# 按版本号更新 agent-whp/deployment.yaml（Deployment 名、版本标签/注解、镜像、LGCHAT_VERSION），并提交。
#
# 环境变量：
#   ACTION            deploy | rollback
#   TARGET_IMAGE      deploy 必填；rollback 留空时自动从 deployment.yaml 历史中取上一版镜像
#   BUILD_NUMBER      Jenkins 构建号（写入 commit message）
#   IMAGE_REVISIONS   形如 "ci-7=abc123;ci-8=def456" 的版本→代码提交映射（写入 git-commit 注解）
set -eu

cd /gitops/agent-whp

ACTION="${ACTION:-deploy}"
TARGET_IMAGE="${TARGET_IMAGE:-}"
BUILD_NUMBER="${BUILD_NUMBER:-manual}"

CURRENT_IMAGE="$(sed -n 's/^[[:space:]]*image: \(agent-whp:.*\)$/\1/p' deployment.yaml | head -n 1)"
if [ -z "$CURRENT_IMAGE" ]; then
  echo "GITOPS_ERROR=deployment.yaml 中找不到 agent-whp 镜像行"
  exit 1
fi
CURRENT_VERSION="${CURRENT_IMAGE#agent-whp:}"

if [ -n "$(git status --porcelain)" ]; then
  echo "GITOPS_ERROR=GitOps 工作区不干净，请先处理以下变更:"
  git status --porcelain
  exit 1
fi

if [ "$ACTION" = "deploy" ]; then
  if [ -z "$TARGET_IMAGE" ]; then
    echo "GITOPS_ERROR=deploy 需要 TARGET_IMAGE"
    exit 1
  fi
else
  if [ -z "$TARGET_IMAGE" ]; then
    for commit in $(git log --format=%H -- deployment.yaml); do
      img="$(git show "${commit}:deployment.yaml" 2>/dev/null \
        | sed -n 's/^[[:space:]]*image: \(agent-whp:.*\)$/\1/p' | head -n 1 || true)"
      if [ -n "$img" ] && [ "$img" != "$CURRENT_IMAGE" ]; then
        TARGET_IMAGE="$img"
        break
      fi
    done
  fi
  if [ -z "$TARGET_IMAGE" ]; then
    echo "GITOPS_ERROR=GitOps 历史中找不到上一版镜像"
    exit 1
  fi
fi

TARGET_VERSION="${TARGET_IMAGE#agent-whp:}"
CURRENT_NAME_VERSION="$(printf '%s' "$CURRENT_VERSION" | tr '.' '-')"
TARGET_NAME_VERSION="$(printf '%s' "$TARGET_VERSION" | tr '.' '-')"

# 从镜像版本映射里找到该版本对应的代码 commit
APP_REVISION="${APP_REVISION:-}"
if [ -z "$APP_REVISION" ] || [ "$APP_REVISION" = "unknown" ]; then
  if [ -n "${IMAGE_REVISIONS:-}" ]; then
    APP_REVISION="$(printf '%s\n' "$IMAGE_REVISIONS" | tr ';' '\n' | sed -n "s/^${TARGET_VERSION}=//p" | head -n 1)"
  fi
fi
[ -n "$APP_REVISION" ] || APP_REVISION="unknown"

if [ "$CURRENT_VERSION" = "$TARGET_VERSION" ]; then
  # 确保标签指向包含该版本清单的最新提交
  git tag -f "$TARGET_VERSION" HEAD >/dev/null
  echo "GITOPS_CHANGED=0"
  echo "GITOPS_IMAGE_BEFORE=$CURRENT_IMAGE"
  echo "GITOPS_TARGET_IMAGE=$TARGET_IMAGE"
  echo "GITOPS_TARGET_VERSION=$TARGET_VERSION"
  echo "GITOPS_TAG=$TARGET_VERSION"
  echo "GITOPS_APP_REVISION=$APP_REVISION"
  echo "GITOPS_COMMIT=$(git rev-parse HEAD)"
  exit 0
fi

# Deployment 名称按 DNS label 规范把版本里的 . 换成 -（如 v1.2.0 -> agent-whp-v1-2-0）
sed -i "s|^  name: agent-whp-.*$|  name: agent-whp-${TARGET_NAME_VERSION}|" deployment.yaml
# 版本号同时出现在 selector/label、注解、镜像 tag、LGCHAT_VERSION 中，统一替换
sed -i "s|${CURRENT_VERSION}|${TARGET_VERSION}|g" deployment.yaml
sed -i "s|^\([[:space:]]*agent-whp/git-commit:\).*$|\1 ${APP_REVISION}|" deployment.yaml
git add deployment.yaml

if [ "$ACTION" = "deploy" ]; then
  MSG="deploy(agent-whp): version ${CURRENT_VERSION} -> ${TARGET_VERSION} (build #${BUILD_NUMBER})"
else
  MSG="rollback(agent-whp): version ${CURRENT_VERSION} -> ${TARGET_VERSION} (build #${BUILD_NUMBER})"
fi

GIT_AUTHOR_NAME="Jenkins CD" GIT_AUTHOR_EMAIL="jenkins-cd@agent-whp.local" \
GIT_COMMITTER_NAME="Jenkins CD" GIT_COMMITTER_EMAIL="jenkins-cd@agent-whp.local" \
git commit -m "$MSG" >/dev/null
# 为版本打 GitOps tag（Argo CD Application 的 targetRevision 指向它，页面即显示 Synced to ci-N）
git tag -f "$TARGET_VERSION" HEAD >/dev/null

echo "GITOPS_CHANGED=1"
echo "GITOPS_IMAGE_BEFORE=$CURRENT_IMAGE"
echo "GITOPS_TARGET_IMAGE=$TARGET_IMAGE"
echo "GITOPS_TARGET_VERSION=$TARGET_VERSION"
echo "GITOPS_TAG=$TARGET_VERSION"
echo "GITOPS_APP_REVISION=$APP_REVISION"
echo "GITOPS_COMMIT=$(git rev-parse HEAD)"
