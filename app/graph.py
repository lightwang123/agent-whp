"""LangGraph 对话编排。

    START ──(search_enabled)──▶ plan_queries ──▶ web_search ──┐
      │                                                       ▼
      └────────────(直接回答)──────────────────────────────▶ generate ──▶ END

- plan_queries：结合当前日期生成搜索关键词（关闭深度思考，快速返回）
- web_search  ：多引擎联网搜索 + 实时天气 + 网页正文抓取
- generate    ：注入搜索来源后调用对话模型（可开启深度思考），流式输出答案/推理
- 记忆        ：AsyncPostgresSaver 以 thread_id（= 会话 id）持久化 messages（多副本共享）
"""

import asyncio
import os
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from . import config, llm, search

HISTORY_LIMIT = 60
MESSAGE_CHAR_LIMIT = 120_000
_MIGRATION_LOCK_KEY = 812_345_002


class ChatState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    model: str
    deep_think: bool
    search_enabled: bool
    question: str
    queries: list[str]
    sources: list[dict]
    answer: str
    reasoning: str


async def plan_queries(state: ChatState) -> dict[str, Any]:
    writer = get_stream_writer()
    writer({"type": "status", "stage": "search_planning"})
    queries = await llm.plan_search_queries(state.get("question") or "", state["model"])
    writer({"type": "search_queries", "queries": queries})
    return {"queries": queries}


async def web_search(state: ChatState) -> dict[str, Any]:
    writer = get_stream_writer()
    sources = await search.gather_sources(state.get("question") or "", state.get("queries") or [])
    writer({"type": "sources", "sources": sources})
    return {"sources": sources}


def _history_messages(state: ChatState) -> list[AnyMessage]:
    history: list[AnyMessage] = []
    for msg in (state.get("messages") or [])[-HISTORY_LIMIT:]:
        if not isinstance(msg, (HumanMessage, AIMessage)):
            continue
        content = llm.message_text(msg).strip()
        if not content:
            continue
        content = content[:MESSAGE_CHAR_LIMIT]
        history.append(HumanMessage(content=content) if isinstance(msg, HumanMessage) else AIMessage(content=content))
    return history


def _source_blocks(sources: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for i, s in enumerate(sources, 1):
        body = s.get("content") or s.get("snippet") or ""
        blocks.append(f"[{i}] {s.get('title', '')}\nURL: {s.get('url', '')}\n内容: {body}")
    return "\n\n".join(blocks)


async def generate(state: ChatState) -> dict[str, Any]:
    writer = get_stream_writer()
    deep_think = bool(state.get("deep_think"))
    writer({"type": "status", "stage": "thinking" if deep_think else "answering"})

    prompt: list[AnyMessage] = [SystemMessage(content=llm.chat_system_prompt())]
    sources = state.get("sources") or []
    if state.get("search_enabled") and sources:
        prompt.append(SystemMessage(content=llm.SEARCH_SYSTEM.format(sources=_source_blocks(sources))))
    prompt.extend(_history_messages(state))

    model_llm = llm.build_llm(state["model"], deep_think=deep_think, streaming=True)
    response = await model_llm.ainvoke(prompt)

    answer = llm.message_text(response)
    reasoning = str((response.additional_kwargs or {}).get("reasoning_content") or "")
    # 只把正式回答写回图状态，推理过程不进入下一轮历史
    return {"messages": [AIMessage(content=answer)], "answer": answer, "reasoning": reasoning}


def route_start(state: ChatState) -> str:
    return "plan_queries" if state.get("search_enabled") else "generate"


def build_graph() -> StateGraph:
    builder = StateGraph(ChatState)
    builder.add_node("plan_queries", plan_queries)
    builder.add_node("web_search", web_search)
    builder.add_node("generate", generate)
    builder.add_conditional_edges(
        START,
        route_start,
        {"plan_queries": "plan_queries", "generate": "generate"},
    )
    builder.add_edge("plan_queries", "web_search")
    builder.add_edge("web_search", "generate")
    builder.add_edge("generate", END)
    return builder


class GraphService:
    """管理编译后的图与 PostgreSQL checkpointer 的生命周期。"""

    def __init__(self) -> None:
        self.graph: Any = None
        self._saver: AsyncPostgresSaver | None = None
        self._pool: AsyncConnectionPool | None = None

    async def start(self) -> None:
        self._pool = AsyncConnectionPool(
            conninfo=config.database_url(),
            min_size=1,
            max_size=int(os.environ.get("LGCHAT_CHECKPOINTER_POOL_MAX", "8")),
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        await self._pool.open(wait=True, timeout=30)
        self._saver = AsyncPostgresSaver(self._pool)
        await self._setup_schema()
        self.graph = build_graph().compile(checkpointer=self._saver)

    async def _setup_schema(self) -> None:
        # 多副本同时启动时串行执行 checkpoint 迁移，避免并发写 checkpoint_migrations。
        # 注意用 try_advisory_lock 轮询而不是阻塞锁：setup 含 CREATE INDEX CONCURRENTLY，
        # 会等待所有活跃事务结束，阻塞等待锁的连接会持有事务快照导致双方死锁。
        assert self._saver is not None and self._pool is not None
        async with self._pool.connection() as conn:
            while True:
                cur = await conn.execute("SELECT pg_try_advisory_lock(%s) AS ok", (_MIGRATION_LOCK_KEY,))
                row = await cur.fetchone()
                if row and row["ok"]:
                    break
                await asyncio.sleep(0.5)
            try:
                await self._saver.setup()
            finally:
                await conn.execute("SELECT pg_advisory_unlock(%s)", (_MIGRATION_LOCK_KEY,))

    async def stop(self) -> None:
        if self._pool is not None:
            await self._pool.close()
        self.graph = None
        self._saver = None
        self._pool = None

    async def reset_thread(self, thread_id: str, history: list[dict[str, Any]]) -> None:
        """清空会话的图记忆，并用给定历史重新播种（编辑 / 重新生成时使用）。"""
        if self._saver is None or self.graph is None:
            return
        await self._saver.adelete_thread(thread_id)
        seeded: list[AnyMessage] = []
        for m in history:
            content = (m.get("content") or "").strip()
            if not content or m.get("role") not in ("user", "assistant"):
                continue
            content = content[:MESSAGE_CHAR_LIMIT]
            if m["role"] == "user":
                seeded.append(HumanMessage(content=content))
            else:
                seeded.append(AIMessage(content=content))
        if seeded:
            await self.graph.aupdate_state(
                {"configurable": {"thread_id": thread_id}},
                {"messages": seeded},
                as_node="generate",
            )

    async def delete_thread(self, thread_id: str) -> None:
        if self._saver is not None:
            await self._saver.adelete_thread(thread_id)


graphs = GraphService()
