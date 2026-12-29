import json
import os
import time
import uuid
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from . import config

_SCHEMA_LOCK_KEY = 812_345_001

_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '新对话',
        model TEXT,
        created_at DOUBLE PRECISION NOT NULL,
        updated_at DOUBLE PRECISION NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        reasoning TEXT,
        sources TEXT,
        attachments TEXT,
        attachment_text TEXT,
        model TEXT,
        deep_think INTEGER NOT NULL DEFAULT 0,
        search INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at DOUBLE PRECISION NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages (conversation_id, seq)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_messages_conv_seq ON messages (conversation_id, seq)",
    "CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations (updated_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS uploads (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        size BIGINT NOT NULL,
        chars INTEGER NOT NULL,
        text TEXT NOT NULL,
        created_at DOUBLE PRECISION NOT NULL
    )
    """,
)

_pool: AsyncConnectionPool | None = None


def _get_pool() -> AsyncConnectionPool:
    if _pool is None:
        raise RuntimeError("数据库尚未初始化")
    return _pool


async def init() -> None:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(
            conninfo=config.database_url(),
            min_size=1,
            max_size=int(os.environ.get("LGCHAT_DB_POOL_MAX", "8")),
            open=False,
            kwargs={"row_factory": dict_row},
        )
    await _pool.open(wait=True, timeout=30)
    async with _pool.connection() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK_KEY,))
        for stmt in _SCHEMA_STATEMENTS:
            await conn.execute(stmt)


async def close() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def _conv_dto(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "model": row["model"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _msg_dto(row: dict[str, Any], with_text: bool = False) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "seq": row["seq"],
        "role": row["role"],
        "content": row["content"],
        "reasoning": row["reasoning"] or "",
        "sources": json.loads(row["sources"]) if row["sources"] else [],
        "attachments": json.loads(row["attachments"]) if row["attachments"] else [],
        "model": row["model"],
        "deep_think": bool(row["deep_think"]),
        "search": bool(row["search"]),
        "error": row["error"],
        "created_at": row["created_at"],
    }
    if with_text:
        dto["attachment_text"] = row["attachment_text"] or ""
    return dto


async def list_conversations() -> list[dict[str, Any]]:
    async with _get_pool().connection() as conn:
        cur = await conn.execute("SELECT * FROM conversations ORDER BY updated_at DESC")
        rows = await cur.fetchall()
    return [_conv_dto(r) for r in rows]


async def create_conversation(model: str | None = None, title: str = "新对话") -> dict[str, Any]:
    now = time.time()
    cid = uuid.uuid4().hex
    async with _get_pool().connection() as conn:
        cur = await conn.execute(
            "INSERT INTO conversations (id, title, model, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING *",
            (cid, title, model, now, now),
        )
        row = await cur.fetchone()
    return _conv_dto(row)


async def get_conversation(cid: str) -> dict[str, Any] | None:
    async with _get_pool().connection() as conn:
        cur = await conn.execute("SELECT * FROM conversations WHERE id = %s", (cid,))
        row = await cur.fetchone()
    return _conv_dto(row) if row else None


async def update_conversation(cid: str, *, title: str | None = None, model: str | None = None,
                              touch: bool = True) -> dict[str, Any] | None:
    sets, params = [], []
    if title is not None:
        sets.append("title = %s")
        params.append(title)
    if model is not None:
        sets.append("model = %s")
        params.append(model)
    if touch:
        sets.append("updated_at = %s")
        params.append(time.time())
    async with _get_pool().connection() as conn:
        if sets:
            await conn.execute(
                f"UPDATE conversations SET {', '.join(sets)} WHERE id = %s", params + [cid]
            )
        cur = await conn.execute("SELECT * FROM conversations WHERE id = %s", (cid,))
        row = await cur.fetchone()
    return _conv_dto(row) if row else None


async def delete_conversation(cid: str) -> bool:
    async with _get_pool().connection() as conn:
        await conn.execute("DELETE FROM messages WHERE conversation_id = %s", (cid,))
        cur = await conn.execute("DELETE FROM conversations WHERE id = %s", (cid,))
        return cur.rowcount > 0


async def list_messages(cid: str, with_text: bool = False) -> list[dict[str, Any]]:
    async with _get_pool().connection() as conn:
        cur = await conn.execute(
            "SELECT * FROM messages WHERE conversation_id = %s ORDER BY seq ASC", (cid,)
        )
        rows = await cur.fetchall()
    return [_msg_dto(r, with_text=with_text) for r in rows]


async def get_message_attachment_text(mid: str) -> str | None:
    async with _get_pool().connection() as conn:
        cur = await conn.execute("SELECT attachment_text FROM messages WHERE id = %s", (mid,))
        row = await cur.fetchone()
    return row["attachment_text"] if row else None


async def add_message(cid: str, role: str, content: str = "", **kwargs: Any) -> dict[str, Any]:
    now = time.time()
    mid = kwargs.pop("id", None) or uuid.uuid4().hex

    def _json(v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, str):
            return v
        return json.dumps(v, ensure_ascii=False)

    async with _get_pool().connection() as conn:
        # 同一会话的消息序号串行分配，避免多副本并发写入时 seq 冲突
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (cid,))
        cur = await conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS m FROM messages WHERE conversation_id = %s", (cid,)
        )
        row = await cur.fetchone()
        seq = int(row["m"]) + 1
        cur = await conn.execute(
            """INSERT INTO messages (id, conversation_id, seq, role, content, reasoning, sources,
                   attachments, attachment_text, model, deep_think, search, error, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING *""",
            (
                mid, cid, seq, role, content or "",
                kwargs.get("reasoning"),
                _json(kwargs.get("sources")),
                _json(kwargs.get("attachments")),
                kwargs.get("attachment_text"),
                kwargs.get("model"),
                int(bool(kwargs.get("deep_think"))),
                int(bool(kwargs.get("search"))),
                kwargs.get("error"),
                now,
            ),
        )
        mrow = await cur.fetchone()
        await conn.execute("UPDATE conversations SET updated_at = %s WHERE id = %s", (now, cid))
    return _msg_dto(mrow)


async def delete_messages_from(cid: str, seq: int) -> None:
    """删除 seq 及之后的所有消息。"""
    async with _get_pool().connection() as conn:
        await conn.execute(
            "DELETE FROM messages WHERE conversation_id = %s AND seq >= %s", (cid, seq)
        )
        await conn.execute(
            "UPDATE conversations SET updated_at = %s WHERE id = %s", (time.time(), cid)
        )


async def save_upload(aid: str, name: str, size: int, chars: int, text: str) -> None:
    async with _get_pool().connection() as conn:
        await conn.execute(
            """INSERT INTO uploads (id, name, size, chars, text, created_at)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (id) DO NOTHING""",
            (aid, name, size, chars, text, time.time()),
        )


async def get_upload(aid: str) -> dict[str, Any] | None:
    async with _get_pool().connection() as conn:
        cur = await conn.execute(
            "SELECT id, name, size, chars, text FROM uploads WHERE id = %s", (aid,)
        )
        return await cur.fetchone()


async def ping() -> bool:
    """健康检查：确认业务库可读。"""
    try:
        async with _get_pool().connection() as conn:
            await conn.execute("SELECT 1")
        return True
    except Exception:
        return False
