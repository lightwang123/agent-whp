# Jenkins → Argo CD 部署与回滚说明

本文说明如何按 Git tag 编译 `agent-whp`，把 Jenkins 编译好的镜像手动更新到 Argo CD 的 `agent-whp` 应用，以及如何回滚；同时说明版本号（`v1.2.0`）在 Jenkins、Docker 镜像、GitOps 清单、Kubernetes 资源与健康接口中的对齐方式。

## 1. 版本号约定与对齐

版本号来源：**Git tag**（语义化版本，例如 `v1.2.0`）。Jenkins CI 只拉取指定 tag 的代码进行编译检查与镜像构建，不再使用 `ci-构建号` 作为版本（旧 `ci-N` 镜像仍兼容手动更新/回滚）。

| 位置 | 形式 |
| --- | --- |
| Git 仓库 tag | `git tag v1.2.0 && git push origin v1.2.0` |
| Jenkins CI 构建 | 参数 `TAG`（默认 `latest`=远端最新 `v*` tag，也可指定 `v1.2.0`）；只检出 `refs/tags/<TAG>`；显示名 `#N · v1.2.0 · <commit短sha>`；描述 `version=v1.2.0 tag=v1.2.0 image=agent-whp:v1.2.0 commit=<全sha>` |
| Docker 镜像 | `agent-whp:v1.2.0`；镜像标签 `org.opencontainers.image.version=v1.2.0`、`org.opencontainers.image.revision=<git commit>` |
| GitOps 清单 `deployment.yaml` | `metadata.name: agent-whp-v1-2-0`（点号按 DNS label 规范换成 `-`）、`app.kubernetes.io/version: v1.2.0`、`image: agent-whp:v1.2.0`、`LGCHAT_VERSION: v1.2.0`、注解 `agent-whp/version` / `agent-whp/git-commit`；GitOps 版本 tag：`v1.2.0` |
| Kubernetes 资源 | Deployment `agent-whp-v1-2-0` → ReplicaSet `agent-whp-v1-2-0-<pod-template-hash>` → Pod `agent-whp-v1-2-0-<pod-template-hash>-<随机后缀>` |
| 应用健康接口 | `GET /api/health` 返回 `{"status":"ok","version":"v1.2.0","checks":{...}}` |
| Jenkins CD 构建 | 显示名 `#M · deploy v1.2.0` / `#M · rollback ...`；描述 `version=v1.2.0 image=agent-whp:v1.2.0 appCommit=<sha> gitopsCommit=<sha>` |

**关于 Pod 名称**：Kubernetes 中 Deployment 创建的 Pod 名称由
`<Deployment名>-<ReplicaSet的pod-template-hash>-<5位随机后缀>` 组成，后两段由控制器生成、无法自定义。
Pod 模板哈希由 Pod 模板内容计算，镜像/标签不变时哈希不变。现在把版本号放进 Deployment 名与 Pod 模板
（`name`、`app.kubernetes.io/version`、`agent-whp/version`、`LGCHAT_VERSION`），因此：

- 副本名以版本号开头：`agent-whp-ci-7-b44557894-7sk7v`；
- 每次发版版本号变化 → Pod 模板变化 → 新 ReplicaSet 哈希也变化；
- Argo CD Application 已开启 `PruneLast=true`：先等新版本 Deployment Healthy，再清理旧版本 Deployment，避免副本同时存在造成混乱/中断。

## 2. 流程概览

```
Git 仓库 tag（v1.2.0）
   │
Jenkins agent-whp-ci（只检出 refs/tags/<TAG> + 编译检查 + docker build）
   └─ 产出镜像 agent-whp:v1.2.0（带 version/revision 标签；不会自动触碰集群）
          │
          │  人工在 Jenkins 触发 agent-whp-cd（参数化：ACTION / VERSION / ROLLBACK_VERSION）
          ▼
0. 进入 Manual Approval 阶段暂停，等待管理员在 Jenkins 页面点击「确认并继续」
   （60 分钟未确认自动中止；确认前不会修改 GitOps 仓库、不会同步 Argo CD）
1. 将镜像 docker save | ctr images import 到 kind 节点 argocd-demo-control-plane
2. 通过 alpine/git 辅助容器挂载 GitOps 仓库（宿主机 C:\agent-whp-gitops → D:\AI学习\k8s\git），
   按版本号更新 deployment.yaml（Deployment 名 agent-whp-v1-2-0、标签/注解、镜像、LGCHAT_VERSION）并提交，
   同时打 GitOps 版本标签（tag）`v1.2.0`
3. 更新 Argo CD Application：把 `targetRevision` 指向版本 tag `v1.2.0`，并写入
   `spec.info`（service-version / image / app-commit / gitops-commit）与 `agent-whp/*` 注解/标签
4. 调用 Argo CD API：刷新仓库 → sync → 轮询同步到新 commit 且 Healthy
5. 轮询 NodePort 健康接口 http://host.docker.internal:18081/api/health，返回 version 与当前版本一致
```

**在 Argo CD 页面确认版本**：

- 顶部 SYNC STATUS 直接显示 `Synced to ci-N (<gitops commit>)`（`targetRevision` 即版本 tag）；
- 应用 DETAILS → SUMMARY 显示 `IMAGES: agent-whp:ci-N` 与 `INFO: service-version=ci-N、image、app-commit、gitops-commit`；
- 资源树显示 `deploy agent-whp-ci-N` → `rs agent-whp-ci-N-<hash>` → `pod agent-whp-ci-N-<hash>-<随机>`，Pod 带标签 `app.kubernetes.io/version=ci-N` 与注解 `agent-whp/version=ci-N`；
- 服务健康接口 `GET http://127.0.0.1:18081/api/health` 返回 `"version":"ci-N"`。

- GitOps 仓库：`git://git-server:9418/agent-whp`（Argo CD Application `agent-whp` 自动同步 + selfHeal + PruneLast；`targetRevision` 由 CD 脚本指向版本 tag `v1.2.0`）
- Argo CD UI：<http://127.0.0.1:18080/applications/argocd/agent-whp>
- 服务入口（NodePort 30081 → 宿主机 18081）：<http://127.0.0.1:18081/api/health>
- Jenkins：<http://127.0.0.1:18090>（`admin` / `admin123`）

## 3. Jenkins 作业

### 3.1 `agent-whp-ci`（按 tag 的 CI 构建）

参数：`TAG`（默认 `latest`=远端最新 `v*` tag，也可以填 `v1.2.0`）。流水线先解析并校验 tag，再只检出 `refs/tags/<TAG>` 的代码，执行 `compileall` + `import` 检查后 `docker build`：

```bash
docker build --build-arg APP_VERSION=v1.2.0 --build-arg APP_REVISION=<git commit> \
  -t agent-whp:v1.2.0 -t agent-whp:ci .
```

- 构建显示名/描述自动带上 tag 版本号、镜像 tag、commit；
- 构建完成后**不会自动触碰 GitOps 仓库、Argo CD 或 Kubernetes 集群**，只打印提示，必须由人工通过 `agent-whp-cd` 或 HTTP 接口触发部署。

### 3.2 `agent-whp-cd`（手动发布/回滚）

参数：

| 参数 | 说明 |
| --- | --- |
| `ACTION` | `deploy`（默认）：把指定版本更新到 Argo CD；`rollback`：回滚到上一版 |
| `VERSION` | 仅 `deploy` 使用：`latest`（默认，优先取 Docker 主机上最高语义化版本 tag 如 `v1.2.0`，无 `v*` 时兼容旧的 `agent-whp:ci-<N>`）、`v1.2.0`、`ci-9` 或完整镜像名 |
| `ROLLBACK_VERSION` | 仅 `rollback` 使用：目标版本号；留空则从 GitOps 仓库 `deployment.yaml` 历史中查找上一版版本 |

作业依赖的 Jenkins 凭据：Secret Text `argocd-admin-password`（Argo CD admin 密码，来自集群 Secret `argocd-initial-admin-secret`）。

脚本：

- `deploy/jenkins/argocd-cd.sh`：Jenkins 容器内执行（载入 kind 镜像、调用 Argo CD API、健康检查、写 `cd-result.env` 供作业显示名/描述使用）
- `deploy/jenkins/gitops-update.sh`：在 `alpine/git` 辅助容器内按版本号修改 GitOps 仓库并提交

## 4. 手动更新到 Argo CD

> 注意：如果 `VERSION` 与 GitOps 当前版本相同（例如当前已是 `v1.2.0` 又部署 `v1.2.0`），脚本会输出 `GITOPS_CHANGED=0`，不会产生新提交或滚动更新，只会刷新 Argo CD Application 并同步状态。要看到版本变更，请创建/推送新的 Git tag，用 `agent-whp-ci` 按新 tag 构建，再部署；或回滚到其他版本。

> `agent-whp-ci` 只负责按 tag 编译与构建镜像，**不会自动触发** `agent-whp-cd`、不会改 GitOps、不会同步 Argo CD。部署只能通过下面的人工入口（Jenkins 页面或 HTTP 接口）触发。

### 4.1 Jenkins 页面操作

1. Jenkins 打开 `agent-whp-ci` → **Build with Parameters**，填 `TAG`（如 `v1.2.0`，留 `latest` 取远端最新 `v*` tag），点击 Build，等待成功。
2. Jenkins 打开 `agent-whp-cd` → **Build with Parameters**：
   - `ACTION=deploy`
   - `VERSION=latest`（取最新 tag 版本）或指定 `v1.2.0`
   - 点击 Build。
3. **人工确认（必须）**：作业会停在 `Manual Approval` 阶段（构建描述显示“等待人工确认”，页面进入 `Paused for Input`）。管理员在 Jenkins 打开该次构建的 `input` 页面，点击 **「确认并继续」** 后才会真正修改 GitOps 仓库并同步 Argo CD；点击 `Abort` 则取消发布且不改动任何环境。
4. 等待流水线完成，按日志确认：
   - `GitOps commit=<sha> version=v1.2.0 image=agent-whp:v1.2.0`
   - `Argo CD 已同步到 ... 且应用 Healthy`
   - `服务健康检查通过：{"status":"ok","version":"v1.2.0",...}`

### 4.2 手动更新 HTTP 接口（Jenkins Remote API）

认证方式：Jenkins 用户 **API Token**（右上角用户名 → 账户/Account → **安全/Security**，或直接打开 <http://127.0.0.1:18090/me/security/> → API Token → Add new Token；Token 值只在创建时显示一次）。使用 Basic Auth：`-u <用户名>:<API_TOKEN>`。演示环境当前已生成 Token 名称 `agent-whp-cd-api`。

```bash
# 手动更新到指定版本（v1.2.0）；VERSION=latest 表示 Docker 主机上最新 v* tag（兼容 ci-N）
curl -u admin:<API_TOKEN> -X POST \
  "http://127.0.0.1:18090/job/agent-whp-cd/buildWithParameters?ACTION=deploy&VERSION=v1.2.0"

# 手动更新到最新 tag 版本
curl -u admin:<API_TOKEN> -X POST \
  "http://127.0.0.1:18090/job/agent-whp-cd/buildWithParameters?ACTION=deploy&VERSION=latest"

# 手动回滚（ROLLBACK_VERSION 留空 = 自动取 GitOps 上一版；也可指定目标版本）
curl -u admin:<API_TOKEN> -X POST \
  "http://127.0.0.1:18090/job/agent-whp-cd/buildWithParameters?ACTION=rollback&ROLLBACK_VERSION="

# 查询最近一次 CD 构建状态
curl -u admin:<API_TOKEN> \
  "http://127.0.0.1:18090/job/agent-whp-cd/lastBuild/api/json?tree=number,building,result,displayName,description"
```

- 触发成功返回 `201 Created` 与 `Location: .../queue/item/<id>/`；
- 接口只负责排队触发构建，作业仍会停在 `Manual Approval`；管理员在
  `http://127.0.0.1:18090/job/agent-whp-cd/<构建号>/input/` 点击「确认并继续」后才会修改 GitOps 仓库并同步 Argo CD；
- 也可使用仓库自带脚本调用接口：

```bash
export JENKINS_API_TOKEN=<API_TOKEN>
bash deploy/jenkins/trigger-cd.sh deploy latest     # 发布最新 tag 版本
bash deploy/jenkins/trigger-cd.sh deploy v1.2.0    # 发布指定 tag 版本
bash deploy/jenkins/trigger-cd.sh rollback         # 回滚到上一版
```

Argo CD UI 中可以看到 Deployment `agent-whp-v1-2-0`、副本 `agent-whp-v1-2-0-<hash>-<rand>`、版本标签 `app.kubernetes.io/version: v1.2.0`、2 个副本 Healthy。

## 5. 回滚

1. Jenkins 打开 `agent-whp-cd` → **Build with Parameters**：
   - `ACTION=rollback`
   - `ROLLBACK_VERSION` 留空（自动回滚到 GitOps 历史上一版版本）或指定目标，例如 `v1.1.0` / `ci-9`
   - 点击 Build。
2. 同样需要在 `Manual Approval` 阶段由管理员点击 **「确认并继续」**，确认后才会提交回滚 commit 并同步 Argo CD。
3. 脚本会提交一条 `rollback(agent-whp): version X -> Y` 的 GitOps commit，Deployment 名、标签、镜像、`LGCHAT_VERSION` 一起回到目标版本；等待 Argo CD 同步 Healthy 与健康检查通过。

> 回滚通过 GitOps 提交实现（而不是直接改集群），Argo CD 历史记录与 Git 历史保持可追溯；再次执行 `deploy` 即可重新升级。

## 6. 集群前置条件（已在本演示环境配置）

- `agent-whp` 命名空间内：
  - Deployment `agent-whp-vX-Y-Z`（2 副本，连接 `postgres` 服务，镜像由 GitOps `deployment.yaml` 指定，`imagePullPolicy: Never`）
  - StatefulSet + Service `postgres`（PostgreSQL 17，PVC `standard` 存储类）
  - Service `agent-whp`（NodePort 30081 → 宿主机 18081，selector 仅 `app: agent-whp`，兼容新旧版本切换）
  - Secret `agent-whp-secrets`（`LGCHAT_API_KEY`）与 `agent-whp-db`（`POSTGRES_PASSWORD`，不在 Git 中，需提前创建）
- 镜像需存在于 kind 节点 containerd（CD 脚本在部署前自动 `docker save | ctr images import`）。
- Jenkins 容器要求：`docker`（挂载 `/var/run/docker.sock`）、`git`、`curl`、`jq`（位于 `/var/jenkins_home/bin/jq`），能访问 `host.docker.internal:18080`（Argo CD）与 `host.docker.internal:18081`（服务）。
- GitOps 仓库通过宿主机目录绑定：`C:\agent-whp-gitops` → 辅助容器 `/gitops`。`C:\agent-whp-gitops` 是指向 `D:\AI学习\k8s\git` 的目录联接（Junction），用 ASCII 路径避免中文路径经 Jenkins 环境变量传递到 Docker 时出现编码问题：
  ```bat
  mklink /J C:\agent-whp-gitops D:\AI学习\k8s\git
  ```

## 7. 操作速查

### 7.1 发布新版本（Git tag → CI 构建 → 人工确认发布）

```bash
# 1. 本地打 tag 并推送（版本号即 Git tag）
git tag -a v1.2.1 -m "v1.2.1"
git push origin v1.2.1

# 2. Jenkins CI 按 tag 构建镜像（只编译，不自动更新 Argo CD）
# 页面：http://127.0.0.1:18090/job/agent-whp-ci/build?delay=0sec → TAG=v1.2.1（或 latest）
curl -u admin:<API_TOKEN> -X POST \
  "http://127.0.0.1:18090/job/agent-whp-ci/buildWithParameters?TAG=v1.2.1"

# 3. 手动触发 CD 更新到 Argo CD（页面或接口二选一）
# 页面：http://127.0.0.1:18090/job/agent-whp-cd/build?delay=0sec
#        ACTION=deploy，VERSION=v1.2.1（或 latest）
JENKINS_API_TOKEN=<API_TOKEN> bash deploy/jenkins/trigger-cd.sh deploy v1.2.1

# 4. 打开该次构建的人工确认页，点击「确认并继续」后才真正更新
#    http://127.0.0.1:18090/job/agent-whp-cd/<构建号>/input/
```

验证：

```bash
kubectl -n agent-whp get deploy,pods -o wide
kubectl -n argocd get application agent-whp -o jsonpath='{.spec.source.targetRevision} {.status.sync.status} {.status.health.status}'
curl -s http://127.0.0.1:18081/api/health
```

当前环境已构建并部署 `v1.2.0`：Deployment `agent-whp-v1-2-0`（2/2），Argo `targetRevision=v1.2.0`、`Synced / Healthy`，健康接口返回 `"version":"v1.2.0"`。

### 7.2 回滚

```bash
# 页面：agent-whp-cd → ACTION=rollback，ROLLBACK_VERSION 留空（自动上一版）或指定 ci-9 / v1.1.0
JENKINS_API_TOKEN=<API_TOKEN> bash deploy/jenkins/trigger-cd.sh rollback   # 自动上一版
# 同样需要在 /job/agent-whp-cd/<构建号>/input/ 点击「确认并继续」
```

### 7.3 查询状态

```bash
# Jenkins 最近一次 CD 构建
curl -u admin:<API_TOKEN> \
  "http://127.0.0.1:18090/job/agent-whp-cd/lastBuild/api/json?tree=number,building,result,displayName,description"
# Jenkins 最近一次 CI 构建
curl -u admin:<API_TOKEN> \
  "http://127.0.0.1:18090/job/agent-whp-ci/lastBuild/api/json?tree=number,result,displayName,description"

# Argo CD 应用 JSON / 镜像与版本信息
TOKEN=$(curl -s -X POST http://127.0.0.1:18080/api/v1/session -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<ARGO_PASSWORD>"}' | jq -r .token)
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:18080/api/v1/applications/agent-whp \
  | jq '{targetRevision:.spec.source.targetRevision, info:.spec.info, sync:.status.sync.status, health:.status.health.status}'

# GitOps 仓库历史与版本 tag
git -C /c/agent-whp-gitops/agent-whp log --oneline -5
git -C /c/agent-whp-gitops/agent-whp tag -l
```

## 8. 环境清单（演示环境）

| 项目 | 值 |
| --- | --- |
| Jenkins | <http://127.0.0.1:18090>，账号 `admin` / `admin123`；API Token 在 <http://127.0.0.1:18090/me/security/> 生成（当前 Token 名称 `agent-whp-cd-api`） |
| Jenkins 作业 | `agent-whp-ci`（参数 `TAG`，只编译）、`agent-whp-cd`（参数 `ACTION/VERSION/ROLLBACK_VERSION`，人工确认） |
| Jenkins 作业源文件 | `D:\AI学习\k8s\jenkins\agent-whp-ci.groovy` / `agent-whp-ci-config.xml` / `agent-whp-cd.groovy` / `agent-whp-cd-config.xml` |
| Jenkins 容器 | `docker` CLI + `/var/run/docker.sock`、`git`、`curl`、`jq`（`/var/jenkins_home/bin/jq`）；凭据 `argocd-admin-password` |
| Jenkins 辅助挂载 | `C:\agent-whp-gitops`（Junction → `D:\AI学习\k8s\git`），CD 用 `alpine/git` 容器挂到 `/gitops` |
| Argo CD | <http://127.0.0.1:18080/applications/argocd/agent-whp>，账号 `admin`；密码来自集群 Secret `argocd-initial-admin-secret` |
| GitOps 仓库 | `git://git-server:9418/agent-whp`（宿主目录 `D:\AI学习\k8s\git\agent-whp`）；Argo Application `agent-whp`（自动同步 + selfHeal + `PruneLast`） |
| Kubernetes | kind 集群 `kind-argocd-demo`，节点容器 `argocd-demo-control-plane`；namespace `agent-whp` |
| 集群资源 | Deployment `agent-whp-v1-2-0`（2 副本）、Service `agent-whp`（NodePort 30081 → 宿主机 18081）、StatefulSet/Service `postgres`（PVC `data-postgres-0`） |
| 集群 Secret | `agent-whp-secrets`（`LGCHAT_API_KEY`）、`agent-whp-db`（`POSTGRES_PASSWORD`）——不在 Git 中 |
| 服务健康接口 | <http://127.0.0.1:18081/api/health> |

## 9. 常见问题与排障

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `/job/agent-whp-cd/<构建号>/input/` 没有输入提示/按钮 | 该构建已结束（SUCCESS/ABORTED），不是等待输入状态 | `input` 页只在 `Manual Approval` 暂停时存在；重新触发 CD 构建，用 `lastBuild/api/json` 确认 `building=true` 且描述为“等待人工确认”，再打开 `/job/agent-whp-cd/lastBuild/input/` |
| 点击「确认并继续」后集群/Argo 看起来没变化 | 目标 `VERSION` 与当前 GitOps 版本相同（`GITOPS_CHANGED=0`，无新提交/滚动更新） | 先创建新 tag 并用 `agent-whp-ci` 构建新镜像，或回滚到其他版本；查看构建日志中的 `GITOPS_CHANGED` |
| 使用 `?token=...` 触发接口返回 403 | 当前安全策略允许匿名无权限，job 级 remote token 不可用 | 使用 Jenkins 用户 API Token（Basic Auth）：`curl -u admin:<API_TOKEN> .../buildWithParameters` |
| API Token 在 `/manage/` 里找不到 | API Token 属于用户个人设置，不在系统管理页 | 打开 <http://127.0.0.1:18090/me/security/> → API Token → Add new Token；值只显示一次 |
| CI 阶段 `pip install` 偶发找不到包 | PyPI 网络临时抖动 | 重跑 `agent-whp-ci` 构建即可（已验证重跑成功） |
| Deployment 名称里的版本是 `v1-2-0` 而不是 `v1.2.0` | Kubernetes 资源名建议使用 DNS label，版本中的 `.` 换成 `-` | 标签/注解/镜像 tag/Argo targetRevision/健康接口均保持 `v1.2.0` |
| 回滚到旧 `ci-9` 后 `appCommit=unknown` | 早期 `ci-N` 镜像未写入 `revision` 标签 | 正常；新 `v*` tag 镜像均带 `version/revision` 标签 |
| Jenkins 控制台中文乱码 | 终端/控制台代码页问题 | 不影响构建与部署结果，浏览器打开 Jenkins 页面显示正常 |

## 10. 验证记录（2026-12-29）

| 验证项 | 方法 | 结果 |
| --- | --- | --- |
| 按 Git tag 构建 | `git tag v1.2.0` 推送后，Jenkins CI `#11`（`TAG=v1.2.0`） | 只检出 `refs/tags/v1.2.0`；镜像 `agent-whp:v1.2.0`，标签 `version=v1.2.0`、`revision=4e7353c...`；显示名 `#11 · v1.2.0 · 4e7353cae450` |
| CI 不自动部署 | 检查 CI 日志与 GitOps/集群 | 仅构建镜像并打印 `BUILD ONLY`，GitOps 无新提交、集群未变化 |
| 人工更新 Argo CD | 触发 CD `#20`（`VERSION=latest` → `v1.2.0`），确认前检查环境 | 确认前停在 `Manual Approval`，GitOps/集群无变化；点「确认并继续」后提交 `05809df`，Deployment `agent-whp-v1-2-0` 2/2，Argo `targetRevision=v1.2.0`、`Synced/Healthy`，健康接口 `version=v1.2.0` |
| 回滚 | CD `ACTION=rollback`（自动上一版 `ci-7`/`ci-9` 等） | 生成 rollback GitOps 提交，Deployment/标签/镜像/版本一起回退，Argo Healthy；再次 deploy 可恢复 |
| API 接口触发 | 使用 API Token 调用 `buildWithParameters`，以及 `trigger-cd.sh` | 返回 `201 Created` + `Location`；构建停在人工确认；`Abort` 后环境无变化 |
| 版本展示对齐 | Argo UI 树视图与 DETAILS → SUMMARY | 顶部显示 `Synced to v1.2.0`；`IMAGES`、`INFO`、Deployment/Pod 名、标签、健康接口均显示 `v1.2.0` |
