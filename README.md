# LangGraph Chat

基于 **LangGraph** 的类 DeepSeek 对话助手：支持 **深度思考**（推理过程实时展示）与 **联网搜索**（多引擎抓取 + 实时天气 + 网页正文，回答带 `[编号]` 引用），可以拿到最新信息。

- 前端：DeepSeek 风格单页应用（侧边栏会话管理、流式 Markdown、可折叠"深度思考"区块、参考来源卡片、深色模式、附件上传、导出 Markdown）
- 后端：FastAPI + LangGraph `StateGraph`（`plan_queries → web_search → generate`）+ `AsyncPostgresSaver` 多轮记忆
- 存储：PostgreSQL 统一保存会话、消息、上传附件与 LangGraph checkpoint；应用进程无本地状态，可直接部署多个 Docker 副本
- 模型：任意 OpenAI 兼容服务（默认 QwenCloud Token Plan，`deepseek-v4.1-flash`，`enable_thinking` 开关推理）

## 快速开始

先启动 PostgreSQL（默认映射在宿主机 `127.0.0.1:15432`，账号密码库名默认 `lgchat`）：

```bat
docker compose up -d postgres
```

再安装依赖并启动应用：

```bat
pip install -r requirements.txt
run.bat
```

或：

```bat
set PYTHONIOENCODING=utf-8
python -m app
```

（`python -m app` 是跨平台启动入口，可用 `LGCHAT_HOST` / `LGCHAT_PORT` 覆盖监听地址与端口，默认 `127.0.0.1:8010`；Windows 下会使用 `SelectorEventLoop` 以兼容 psycopg 异步连接池。）

浏览器打开 <http://127.0.0.1:8010>。API Key 默认读取环境变量 `QWENCLOUD_TOKEN_PLAN_API_KEY`，找不到时回退读取 `~/.qwen/settings.json` 的 `env` 块。

## 配置（环境变量）

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `QWENCLOUD_TOKEN_PLAN_API_KEY` / `LGCHAT_API_KEY` | 模型服务 API Key | 读 `~/.qwen/settings.json` |
| `LGCHAT_API_BASE` | OpenAI 兼容 base URL | `https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1` |
| `LGCHAT_MODEL` | 默认对话模型 | `deepseek-v4.1-flash` |
| `LGCHAT_DATABASE_URL` | PostgreSQL 连接串（优先级最高）；未设置时可用下方 `LGCHAT_DB_*` 或默认本地连接 | `postgresql://lgchat:lgchat@127.0.0.1:15432/lgchat` |
| `LGCHAT_DB_HOST` / `PORT` / `USER` / `PASSWORD` / `NAME` | 分项数据库连接配置（Compose 内使用，指向 `postgres:5432`） | — |
| `LGCHAT_DB_POOL_MAX` | 每个副本业务库连接池上限（checkpointer 另用 8 个连接） | `8` |
| `LGCHAT_CHECKPOINTER_POOL_MAX` | 每个副本 checkpointer 连接池上限 | `8` |
| `LGCHAT_HOST` / `LGCHAT_PORT` | `python -m app` 启动入口的监听地址 / 端口 | `127.0.0.1` / `8010` |
| `LGCHAT_VERSION` | 版本号（展示在 `/api/health`；镜像构建时由 `APP_VERSION` 写入） | `dev` |

## 目录结构

```
app/
  config.py      配置、数据库连接串、路径
  llm.py         ChatOpenAI 封装（reasoning_content 透传、模型列表、搜索词规划、标题生成）
  search.py      联网搜索（头条/360/百度/必应资讯/DuckDuckGo/Bing 轮换 + Open-Meteo 天气 + 正文抓取 + 缓存）
  graph.py       LangGraph 状态图（plan_queries → web_search → generate）与 PostgreSQL checkpointer
  db.py          会话 / 消息 / 上传附件的 PostgreSQL 访问层（psycopg 异步连接池）
  extract.py     附件文本提取（txt/md/pdf/docx/csv/代码等）
  main.py        FastAPI 路由与 SSE 流式输出
  __main__.py    启动入口（python -m app；Windows 下切 SelectorEventLoop）
web/             DeepSeek 风格前端（index.html / css / js）
tests/           冒烟与端到端测试
docs/技术文档.md  完整技术文档
```

## 测试

```bat
python tests\smoke_graph.py        # LangGraph 图：流式 reasoning/content、多轮记忆、记忆重置（需先启动 postgres）
python tests\test_search_live.py   # 联网搜索与天气实测
python tests\api_smoke.py          # 端到端 API（需先启动服务，默认 http://127.0.0.1:8010）
python tests\e2e_ui.py             # 浏览器 UI 端到端（需先启动服务 + playwright）
```

## 部署

支持 Docker Compose 多副本（PostgreSQL + N 个 app 副本 + Caddy 自动 HTTPS/Basic Auth 与负载均衡）+ GitHub Actions CI/CD，详见 [docs/部署文档.md](docs/部署文档.md)。

```bat
copy .env.example .env
:: 编辑 .env：填入 LGCHAT_API_KEY、POSTGRES_PASSWORD，以及 Caddy 的 CHAT_DOMAIN / BASIC_AUTH_HASH
docker compose --profile caddy up -d --build
:: 多副本数量由 .env 的 APP_REPLICAS 控制（默认 2），也可临时指定：
:: docker compose --profile caddy up -d --build --scale app=3
```

## 文档

- [使用说明.md](使用说明.md)：安装配置、界面操作、API 调用示例、常见问题
- [docs/部署文档.md](docs/部署文档.md)：Docker 容器化、Caddy HTTPS/Basic Auth、GitHub Actions CI/CD、备份恢复、运维排障
- [docs/Jenkins-ArgoCD.md](docs/Jenkins-ArgoCD.md)：Jenkins 按 Git tag 构建、手动更新 Argo CD / 回滚、接口触发、环境清单与操作排障
- [docs/技术文档.md](docs/技术文档.md)：实现原理、状态图设计、SSE 协议、搜索策略、数据模型、测试结果与已知限制
