# Jenkins → Argo CD 部署与回滚说明

本文说明如何把 Jenkins 编译好的 `agent-whp` 镜像手动更新到 Argo CD 的 `agent-whp` 应用，以及如何回滚。

## 1. 流程概览

```
Jenkins agent-whp-ci（CI：检查 + docker build）
   └─ 产出镜像 agent-whp:ci-<构建号>（在 Docker 主机上）
          │
          │  Jenkins agent-whp-cd（手动触发，参数化）
          ▼
1. 将镜像 docker save | ctr images import 到 kind 节点 argocd-demo-control-plane
2. 通过 alpine/git 辅助容器挂载 GitOps 仓库（宿主机目录联接 `C:\agent-whp-gitops` → `D:\AI学习\k8s\git`），
   修改 agent-whp/deployment.yaml 的 image 并提交（deploy 或 rollback 提交）
3. 调用 Argo CD API：刷新仓库 → 按新 commit 触发 sync → 轮询同步与 Healthy 状态
4. 轮询 NodePort 健康接口 http://host.docker.internal:18081/api/health = 200
```

- GitOps 仓库：`git://git-server:9418/agent-whp`（Argo CD Application `agent-whp` 监听 `main`，自动同步 + selfHeal）
- Argo CD UI：<http://127.0.0.1:18080/applications/argocd/agent-whp>
- 服务入口（NodePort 30081 → 宿主机 18081）：<http://127.0.0.1:18081/api/health>
- Jenkins：<http://127.0.0.1:18090>（`admin` / `admin123`）

## 2. Jenkins 作业

### 2.1 `agent-whp-ci`（已有）

Checkout GitHub main → `compileall` + `import` 检查 → `docker build`，产出：

- `agent-whp:ci-<BUILD_NUMBER>`（每次构建唯一 tag，用于部署与回滚）
- `agent-whp:ci`（最新构建别名）

构建完成后不会自动触碰集群，等待人工在 `agent-whp-cd` 中更新。

### 2.2 `agent-whp-cd`（新增，Build with Parameters）

参数：

| 参数 | 说明 |
| --- | --- |
| `ACTION` | `deploy`（默认）：更新到指定镜像；`rollback`：回滚镜像 |
| `IMAGE_TAG` | 仅 `deploy` 使用：`latest`（默认，取 Docker 主机上最大的 `agent-whp:ci-<N>`）、`ci-7` 或完整 `agent-whp:ci-7` |
| `ROLLBACK_TAG` | 仅 `rollback` 使用：目标 tag；留空则从 GitOps 仓库 `deployment.yaml` 历史中查找上一版不同镜像 |

作业依赖的 Jenkins 凭据：Secret Text `argocd-admin-password`（Argo CD admin 密码，来自集群 Secret `argocd-initial-admin-secret`）。

脚本：

- `deploy/jenkins/argocd-cd.sh`：Jenkins 容器内执行（载入 kind 镜像、调用 Argo CD API、健康检查）
- `deploy/jenkins/gitops-update.sh`：在 `alpine/git` 辅助容器内修改 GitOps 仓库并提交

## 3. 手动更新到 Argo CD

1. Jenkins 打开 `agent-whp-ci` → Build Now，等待成功（记住构建号 N，例如 7，产出 `agent-whp:ci-7`）。
2. Jenkins 打开 `agent-whp-cd` → **Build with Parameters**：
   - `ACTION=deploy`
   - `IMAGE_TAG=latest`（取最新构建）或指定 `ci-7`
   - 点击 Build。
3. 等待流水线执行完成，按日志确认：
   - `GitOps commit=<sha> image=agent-whp:ci-7`
   - `Argo CD 已同步到 ... 且应用 Healthy`
   - `服务健康检查通过：{"status":"ok",...}`

也可以在 Argo CD UI 的 `agent-whp` 应用里看到新的同步 revision、Deployment 镜像与 2 个副本的 Healthy 状态。

## 4. 回滚

1. Jenkins 打开 `agent-whp-cd` → **Build with Parameters**：
   - `ACTION=rollback`
   - `ROLLBACK_TAG` 留空（自动回滚到 GitOps 历史上一版镜像）或指定目标，例如 `ci-6`
   - 点击 Build。
2. 脚本会提交一条 `rollback(agent-whp): image X -> Y` 的 GitOps commit，并调用 Argo CD 同步；等待 Healthy 与健康检查通过。

> 回滚通过 GitOps 提交实现（而不是直接改集群），Argo CD 历史记录与 Git 历史保持可追溯；再次执行 `deploy` 即可重新升级。

## 5. 集群前置条件（已在本演示环境配置）

- `agent-whp` 命名空间内：
  - Deployment `agent-whp`（2 副本，连接 `postgres` 服务，镜像由 GitOps `deployment.yaml` 指定，`imagePullPolicy: Never`）
  - StatefulSet + Service `postgres`（PostgreSQL 17，PVC `standard` 存储类，数据卷 `data`）
  - Secret `agent-whp-secrets`（`LGCHAT_API_KEY`）与 `agent-whp-db`（`POSTGRES_PASSWORD`，不在 Git 中，需提前创建）
- 镜像需存在于 kind 节点 containerd（`docker save | docker exec -i argocd-demo-control-plane ctr -n k8s.io images import -`），CD 脚本在部署前自动完成这一步。
- Jenkins 容器要求：`docker`（挂载 `/var/run/docker.sock`）、`git`、`curl`、`jq`（位于 `/var/jenkins_home/bin/jq`），能访问 `host.docker.internal:18080`（Argo CD）与 `host.docker.internal:18081`（服务）。
- GitOps 仓库通过宿主机目录绑定：`C:\agent-whp-gitops` → 辅助容器 `/gitops`。`C:\agent-whp-gitops` 是指向 `D:\AI学习\k8s\git` 的目录联接（Junction），用 ASCII 路径避免中文路径经 Jenkins 环境变量传递到 Docker 时出现编码问题：
  ```bat
  mklink /J C:\agent-whp-gitops D:\AI学习\k8s\git
  ```
