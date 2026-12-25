import json
import sqlite3
import time
import uuid
from typing import Any

from . import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '新对话',
    model TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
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
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, seq);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init() -> None:
    config.ensure_dirs()
    with _connect() as conn:
        conn.executescript(_SCHEMA)


def _conv_dto(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "model": row["model"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _msg_dto(row: sqlite3.Row, with_text: bool = False) -> dict[str, Any]:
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


def list_conversations() -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM conversations ORDER BY updated_at DESC"
        ).fetchall()
    return [_conv_dto(r) for r in rows]


def create_conversation(model: str | None = None, title: str = "新对话") -> dict[str, Any]:
    now = time.time()
    cid = uuid.uuid4().hex
    with _connect() as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (cid, title, model, now, now),
        )
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
    return _conv_dto(row)


def get_conversation(cid: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
    return _conv_dto(row) if row else None


def update_conversation(cid: str, *, title: str | None = None, model: str | None = None,
                        touch: bool = True) -> dict[str, Any] | None:
    sets, params = [], []
    if title is not None:
        sets.append("title = ?")
        params.append(title)
    if model is not None:
        sets.append("model = ?")
        params.append(model)
    if touch:
        sets.append("updated_at = ?")
        params.append(time.time())
    if sets:
        params.append(cid)
        with _connect() as conn:
            conn.execute(f"UPDATE conversations SET {', '.join(sets)} WHERE id = ?", params)
    return get_conversation(cid)


def delete_conversation(cid: str) -> bool:
    with _connect() as conn:
        conn.execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
        cur = conn.execute("DELETE FROM conversations WHERE id = ?", (cid,))
    return cur.rowcount > 0


def list_messages(cid: str, with_text: bool = False) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq ASC", (cid,)
        ).fetchall()
    return [_msg_dto(r, with_text=with_text) for r in rows]


def add_message(cid: str, role: str, content: str = "", **kwargs: Any) -> dict[str, Any]:
    now = time.time()
    mid = kwargs.pop("id", None) or uuid.uuid4().hex

    def _json(v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, str):
            return v
        return json.dumps(v, ensure_ascii=False)

    with _connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS m FROM messages WHERE conversation_id = ?", (cid,)
        ).fetchone()
        seq = int(row["m"]) + 1
        conn.execute(
            """INSERT INTO messages (id, conversation_id, seq, role, content, reasoning, sources,
                   attachments, attachment_text, model, deep_think, search, error, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, cid))
        mrow = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
    return _msg_dto(mrow)


def delete_messages_from(cid: str, seq: int) -> None:
    """删除 seq 及之后的所有消息。"""
    with _connect() as conn:
        conn.execute(
            "DELETE FROM messages WHERE conversation_id = ? AND seq >= ?", (cid, seq)
        )
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), cid))


def ping() -> bool:
    """健康检查：确认业务库可读。"""
    try:
        with _connect() as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except Exception:
        return False
