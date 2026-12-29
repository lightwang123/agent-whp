#!/bin/sh
# 在 alpine/git 辅助容器内执行（/gitops 挂载宿主机上的 GitOps 仓库目录）。
# 修改 agent-whp/deployment.yaml 中的镜像 tag 并提交，供 Argo CD 拉取。
#
# 环境变量：
#   ACTION        deploy | rollback
#   TARGET_IMAGE  deploy 必填；rollback 留空时自动从 deployment.yaml 历史中取上一版镜像
#   BUILD_NUMBER  Jenkins 构建号（写入 commit message）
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
  MSG="deploy(agent-whp): image ${CURRENT_IMAGE} -> ${TARGET_IMAGE} (build #${BUILD_NUMBER})"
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
  MSG="rollback(agent-whp): image ${CURRENT_IMAGE} -> ${TARGET_IMAGE} (build #${BUILD_NUMBER})"
fi

if [ "$CURRENT_IMAGE" = "$TARGET_IMAGE" ]; then
  echo "GITOPS_CHANGED=0"
  echo "GITOPS_IMAGE_BEFORE=$CURRENT_IMAGE"
  echo "GITOPS_TARGET_IMAGE=$TARGET_IMAGE"
  echo "GITOPS_COMMIT=$(git rev-parse HEAD)"
  exit 0
fi

sed -i "s|^\([[:space:]]*image: \)agent-whp:.*$|\1${TARGET_IMAGE}|" deployment.yaml
git add deployment.yaml

GIT_AUTHOR_NAME="Jenkins CD" GIT_AUTHOR_EMAIL="jenkins-cd@agent-whp.local" \
GIT_COMMITTER_NAME="Jenkins CD" GIT_COMMITTER_EMAIL="jenkins-cd@agent-whp.local" \
git commit -m "$MSG" >/dev/null

echo "GITOPS_CHANGED=1"
echo "GITOPS_IMAGE_BEFORE=$CURRENT_IMAGE"
echo "GITOPS_TARGET_IMAGE=$TARGET_IMAGE"
echo "GITOPS_COMMIT=$(git rev-parse HEAD)"
