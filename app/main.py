import asyncio
import json
import uuid
from contextlib import aclosing, asynccontextmanager
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessageChunk, HumanMessage
from pydantic import BaseModel

from . import config, db, extract, llm
from .graph import graphs


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.init()
    await graphs.start()
    try:
        yield
    finally:
        await graphs.stop()
        await db.close()


app = FastAPI(title="LangGraph Chat", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

if config.WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(config.WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(
        config.WEB_DIR / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    return FileResponse(config.WEB_DIR / "favicon.svg", media_type="image/svg+xml")


@app.get("/api/health")
async def api_health() -> JSONResponse:
    checks = {"db": await db.ping(), "graph": graphs.graph is not None}
    ok = all(checks.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={
            "status": "ok" if ok else "degraded",
            "version": config.app_version(),
            "checks": checks,
        },
    )


# ---------------------------------------------------------------- models

@app.get("/api/models")
async def api_models() -> dict[str, Any]:
    models = await llm.list_models()
    default = await llm.resolve_model(None)
    return {"models": models, "default": default, "has_key": bool(config.api_key())}


# ---------------------------------------------------------------- uploads

@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    name = file.filename or "file"
    data = await file.read()
    if len(data) > extract.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 30MB 限制")
    try:
        text = await asyncio.to_thread(extract.extract_text, name, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    aid = uuid.uuid4().hex[:16]
    await db.save_upload(aid, name, len(data), len(text), text)
    preview = text[:400]
    return {"id": aid, "name": name, "size": len(data), "chars": len(text), "preview": preview}


async def _load_attachments(ids: list[str]) -> tuple[list[dict], str]:
    metas: list[dict] = []
    blocks: list[str] = []
    for aid in ids[:8]:
        meta = await db.get_upload(str(aid))
        if not meta:
            continue
        metas.append({"id": meta["id"], "name": meta["name"], "size": meta.get("size", 0),
                      "chars": meta.get("chars", 0)})
        blocks.append(f'<file name="{meta["name"]}">\n{meta.get("text", "")}\n</file>')
    return metas, "\n\n".join(blocks)


# ---------------------------------------------------------------- conversations

class ConversationPatch(BaseModel):
    title: str | None = None
    model: str | None = None


@app.get("/api/conversations")
async def api_list_conversations() -> dict[str, Any]:
    return {"conversations": await db.list_conversations()}


@app.post("/api/conversations")
async def api_create_conversation(body: ConversationPatch | None = None) -> dict[str, Any]:
    model = await llm.resolve_model(body.model if body else None)
    return await db.create_conversation(model=model)


@app.get("/api/conversations/{cid}")
async def api_get_conversation(cid: str) -> dict[str, Any]:
    conv = await db.get_conversation(cid)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    return {"conversation": conv, "messages": await db.list_messages(cid)}


@app.patch("/api/conversations/{cid}")
async def api_patch_conversation(cid: str, body: ConversationPatch) -> dict[str, Any]:
    conv = await db.get_conversation(cid)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    title = body.title.strip()[:60] if body.title is not None else None
    updated = await db.update_conversation(cid, title=title, model=body.model, touch=False)
    return updated  # type: ignore[return-value]


@app.delete("/api/conversations/{cid}")
async def api_delete_conversation(cid: str) -> dict[str, Any]:
    if not await db.delete_conversation(cid):
        raise HTTPException(status_code=404, detail="对话不存在")
    await graphs.delete_thread(cid)
    return {"ok": True}


@app.get("/api/conversations/{cid}/export")
async def api_export_conversation(cid: str) -> StreamingResponse:
    conv = await db.get_conversation(cid)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    msgs = await db.list_messages(cid)
    lines = [f"# {conv['title']}", ""]
    for m in msgs:
        if m["role"] == "user":
            lines.append("## 用户")
            if m["attachments"]:
                names = "、".join(a["name"] for a in m["attachments"])
                lines.append(f"> 附件：{names}")
            lines.append("")
            lines.append(m["content"] or "")
            lines.append("")
        else:
            lines.append("## 助手")
            if m.get("reasoning"):
                lines.append("<details><summary>深度思考</summary>")
                lines.append("")
                lines.append(m["reasoning"])
                lines.append("")
                lines.append("</details>")
                lines.append("")
            lines.append(m["content"] or "")
            if m.get("sources"):
                lines.append("")
                lines.append("**参考来源：**")
                for i, s in enumerate(m["sources"], 1):
                    lines.append(f"{i}. [{s['title']}]({s['url']})")
            lines.append("")
    text = "\n".join(lines).strip() + "\n"
    filename = f"{conv['title']}.md"
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "Content-Type": "text/markdown; charset=utf-8",
    }
    return StreamingResponse(iter([text.encode("utf-8")]), media_type="text/markdown; charset=utf-8", headers=headers)


# ---------------------------------------------------------------- chat (SSE)

class ChatRequest(BaseModel):
    content: str = ""
    model: str | None = None
    deep_think: bool = False
    search: bool = False
    attachments: list[str] = []
    mode: str = "chat"  # chat | regenerate | edit
    message_id: str | None = None


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _message_content_for_llm(m: dict[str, Any]) -> str:
    """用户消息 + 附件文本，用作图记忆中的用户输入。"""
    content = m.get("content") or ""
    att_text = m.get("attachment_text") or ""
    if m.get("role") == "user" and att_text:
        if not content.strip():
            content = "请阅读并分析以下附件内容。"
        content = content + "\n\n" + att_text
    return content


def _public_message(dto: dict[str, Any] | None) -> dict[str, Any] | None:
    if dto is None:
        return None
    return {k: v for k, v in dto.items() if k != "attachment_text"}


@app.post("/api/conversations/{cid}/chat")
async def api_chat(cid: str, body: ChatRequest, request: Request) -> StreamingResponse:
    conv = await db.get_conversation(cid)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")

    model = await llm.resolve_model(body.model)
    msgs = await db.list_messages(cid, with_text=True)
    auto_titled = (conv["title"] or "新对话").strip() in ("", "新对话")
    is_first_turn = not any(m["role"] == "assistant" for m in msgs)

    user_message: dict[str, Any] | None = None
    # 非 None 时：用这段历史重置图记忆后再发起本轮（编辑 / 重新生成）
    seed_history: list[dict[str, Any]] | None = None

    if body.mode == "regenerate":
        if not body.message_id or not any(m["id"] == body.message_id and m["role"] == "assistant" for m in msgs):
            raise HTTPException(status_code=400, detail="要重新生成的消息不存在")
        target = next(m for m in msgs if m["id"] == body.message_id)
        await db.delete_messages_from(cid, target["seq"])
        remaining = [m for m in msgs if m["seq"] < target["seq"]]
        if not remaining or remaining[-1]["role"] != "user":
            raise HTTPException(status_code=400, detail="没有可重新生成的用户消息")
        user_message = remaining[-1]
        seed_history = remaining[:-1]
    elif body.mode == "edit":
        if not body.message_id or not any(m["id"] == body.message_id and m["role"] == "user" for m in msgs):
            raise HTTPException(status_code=400, detail="要编辑的消息不存在")
        if not body.content.strip() and not body.attachments:
            raise HTTPException(status_code=400, detail="消息内容不能为空")
        target = next(m for m in msgs if m["id"] == body.message_id)
        await db.delete_messages_from(cid, target["seq"])
        seed_history = [m for m in msgs if m["seq"] < target["seq"]]
        att_metas, att_text = await _load_attachments(body.attachments)
        user_message = await db.add_message(
            cid, "user", body.content.strip(), attachments=att_metas,
            attachment_text=att_text or None, model=model,
            deep_think=body.deep_think, search=body.search,
        )
    else:
        if not body.content.strip() and not body.attachments:
            raise HTTPException(status_code=400, detail="消息内容不能为空")
        att_metas, att_text = await _load_attachments(body.attachments)
        user_message = await db.add_message(
            cid, "user", body.content.strip(), attachments=att_metas,
            attachment_text=att_text or None, model=model,
            deep_think=body.deep_think, search=body.search,
        )

    msgs = await db.list_messages(cid, with_text=True)
    if user_message is not None:
        user_message = next((m for m in msgs if m["id"] == user_message["id"]), user_message)

    question = (user_message or {}).get("content") or ""
    question_for_plan = question
    if not question_for_plan.strip():
        names = "、".join(a["name"] for a in (user_message or {}).get("attachments", []))
        question_for_plan = f"附件：{names}"
    graph_question = _message_content_for_llm(user_message or {})

    # 自动标题：先用首条消息快速生成，流结束后再用模型润色
    if auto_titled:
        new_title = llm.derive_title(question_for_plan)
        await db.update_conversation(cid, title=new_title, model=model, touch=False)
    else:
        await db.update_conversation(cid, model=model, touch=False)
    conv = await db.get_conversation(cid) or conv

    assistant_id = uuid.uuid4().hex
    deep_think = bool(body.deep_think)
    use_search = bool(body.search)
    plan_model = await llm.resolve_model(None)
    title_model = model
    user_message_public = _public_message(user_message)

    async def event_stream():
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        sources: list[dict[str, Any]] = []
        saved = False
        error_text: str | None = None

        async def persist() -> dict[str, Any] | None:
            nonlocal saved
            if saved:
                return None
            saved = True
            content = "".join(content_parts)
            reasoning = "".join(reasoning_parts)
            if content.strip() or reasoning.strip():
                return await db.add_message(
                    cid, "assistant", content, id=assistant_id, reasoning=reasoning or None,
                    sources=sources or None, model=model, deep_think=deep_think,
                    search=use_search, error=error_text,
                )
            return None

        async def persist_quietly() -> None:
            try:
                await asyncio.shield(persist())
            except (asyncio.CancelledError, Exception):
                pass

        try:
            yield _sse({
                "type": "start",
                "conversation": conv,
                "user_message": user_message_public,
                "assistant_id": assistant_id,
                "mode": body.mode,
            })

            if seed_history is not None:
                await graphs.reset_thread(cid, seed_history)

            graph_input: dict[str, Any] = {
                "messages": [HumanMessage(content=graph_question)],
                "model": model,
                "deep_think": deep_think,
                "search_enabled": use_search,
                "question": question_for_plan,
                "queries": [],
                "sources": [],
                "answer": "",
                "reasoning": "",
            }
            cfg = {"configurable": {"thread_id": cid}}

            async with aclosing(
                graphs.graph.astream(graph_input, cfg, stream_mode=["messages", "custom"])
            ) as stream:
                async for stream_mode, data in stream:
                    if stream_mode == "custom":
                        ev = data if isinstance(data, dict) else {}
                        if ev.get("type") == "sources":
                            sources = list(ev.get("sources") or [])
                        yield _sse(ev)
                    elif stream_mode == "messages":
                        chunk, meta = data
                        if (meta or {}).get("langgraph_node") != "generate":
                            continue
                        # 只处理流式分片；LangGraph 会在节点结束时再发一次聚合后的完整 AIMessage
                        if not isinstance(chunk, AIMessageChunk):
                            continue
                        rc = (getattr(chunk, "additional_kwargs", None) or {}).get("reasoning_content")
                        if rc:
                            reasoning_parts.append(str(rc))
                            yield _sse({"type": "reasoning", "delta": str(rc)})
                        text = llm.message_text(chunk)
                        if text:
                            content_parts.append(text)
                            yield _sse({"type": "content", "delta": text})
                    if await request.is_disconnected():
                        break

            # 流式分片未覆盖时的兜底：从图的最终状态取答案/推理/来源
            state = await graphs.graph.aget_state(cfg)
            values = getattr(state, "values", None) or {}
            if not "".join(content_parts) and values.get("answer"):
                content_parts.append(values["answer"])
            if not "".join(reasoning_parts) and values.get("reasoning"):
                reasoning_parts.append(values["reasoning"])
            if not sources and values.get("sources"):
                sources = list(values["sources"])

            final_msg = await persist()
            yield _sse({"type": "done", "message": final_msg, "conversation": conv})

            if auto_titled and is_first_turn and question_for_plan:
                try:
                    refined = await llm.make_title(question_for_plan, title_model)
                    if refined and refined != conv["title"]:
                        updated = await db.update_conversation(cid, title=refined, touch=False)
                        yield _sse({"type": "title", "conversation": updated})
                except Exception:
                    pass
        except asyncio.CancelledError:
            await persist_quietly()
            raise
        except GeneratorExit:
            await persist_quietly()
            raise
        except Exception as exc:  # noqa: BLE001
            error_text = llm.friendly_error(exc)
            await persist_quietly()
            try:
                yield _sse({"type": "error", "message": error_text})
            except Exception:
                pass
        finally:
            await persist_quietly()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.exception_handler(HTTPException)
async def http_exc_handler(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
