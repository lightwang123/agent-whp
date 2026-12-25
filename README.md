# LangGraph Chat

基于 **LangGraph** 的类 DeepSeek 对话助手：支持 **深度思考**（推理过程实时展示）与 **联网搜索**（多引擎抓取 + 实时天气 + 网页正文，回答带 `[编号]` 引用），可以拿到最新信息。

- 前端：DeepSeek 风格单页应用（侧边栏会话管理、流式 Markdown、可折叠"深度思考"区块、参考来源卡片、深色模式、附件上传、导出 Markdown）
- 后端：FastAPI + LangGraph `StateGraph`（`plan_queries → web_search → generate`）+ `AsyncSqliteSaver` 多轮记忆
- 模型：任意 OpenAI 兼容服务（默认 QwenCloud Token Plan，`deepseek-v4.1-flash`，`enable_thinking` 开关推理）

## 快速开始

```bat
pip install -r requirements.txt
run.bat
```

或：

```bat
set PYTHONIOENCODING=utf-8
python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

浏览器打开 <http://127.0.0.1:8010>。API Key 默认读取环境变量 `QWENCLOUD_TOKEN_PLAN_API_KEY`，找不到时回退读取 `~/.qwen/settings.json` 的 `env` 块。

## 配置（环境变量）

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `QWENCLOUD_TOKEN_PLAN_API_KEY` / `LGCHAT_API_KEY` | 模型服务 API Key | 读 `~/.qwen/settings.json` |
| `LGCHAT_API_BASE` | OpenAI 兼容 base URL | `https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1` |
| `LGCHAT_MODEL` | 默认对话模型 | `deepseek-v4.1-flash` |
| `LGCHAT_DATA_DIR` | 数据目录（SQLite / 上传文件） | `./data` |

## 目录结构

```
app/
  config.py      配置与路径
  llm.py         ChatOpenAI 封装（reasoning_content 透传、模型列表、搜索词规划、标题生成）
  search.py      联网搜索（头条/360/百度/必应资讯/DuckDuckGo/Bing 轮换 + Open-Meteo 天气 + 正文抓取 + 缓存）
  graph.py       LangGraph 状态图（plan_queries → web_search → generate）与 SQLite checkpointer
  db.py          会话 / 消息持久化（chat.db）
  extract.py     附件文本提取（txt/md/pdf/docx/csv/代码等）
  main.py        FastAPI 路由与 SSE 流式输出
web/             DeepSeek 风格前端（index.html / css / js）
tests/           冒烟与端到端测试
docs/技术文档.md  完整技术文档
```

## 测试

```bat
python tests\smoke_graph.py        # LangGraph 图：流式 reasoning/content、多轮记忆、记忆重置
python tests\test_search_live.py   # 联网搜索与天气实测
python tests\api_smoke.py          # 端到端 API（需先启动服务，默认 http://127.0.0.1:8010）
python tests\e2e_ui.py             # 浏览器 UI 端到端（需先启动服务 + playwright）
```

## 部署

支持 Docker Compose（Caddy 自动 HTTPS + Basic Auth）+ GitHub Actions CI/CD，详见 [docs/部署文档.md](docs/部署文档.md)。

```bat
copy .env.example .env
:: 编辑 .env 填入 LGCHAT_API_KEY
docker compose up -d --build
:: 访问 http://127.0.0.1:8010/api/health
```

## 文档

- [使用说明.md](使用说明.md)：安装配置、界面操作、API 调用示例、常见问题
- [docs/部署文档.md](docs/部署文档.md)：Docker 容器化、Caddy HTTPS/Basic Auth、GitHub Actions CI/CD、备份恢复、运维排障
- [docs/技术文档.md](docs/技术文档.md)：实现原理、状态图设计、SSE 协议、搜索策略、数据模型、测试结果与已知限制
