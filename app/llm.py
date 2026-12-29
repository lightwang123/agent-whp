"""模型访问层：基于 langchain-openai 的 ChatOpenAI，补回 reasoning_content 透传。"""

import asyncio
import json
import re
import time
from datetime import datetime
from typing import Any

import httpx
from langchain_core.messages import AIMessageChunk, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from . import config

CHAT_SYSTEM = (
    "你是 LangGraph 智能助手，一个乐于助人、回答准确、表达清晰的中文 AI 助手。"
    "除非用户使用其他语言，否则用中文回答。"
    "请使用 Markdown 组织回答：适当使用标题、列表、表格和代码块（代码块请标注语言）。"
    "不要编造事实或链接；不确定时请如实说明并给出可验证的方向。"
)

SEARCH_SYSTEM = (
    "你可以参考下面的联网搜索结果来回答用户的最新问题。"
    "引用来源时，请在相应句子末尾标注 [编号]（例如 [1]、[2]），编号必须对应下面列出的来源，不要编造未列出的编号。"
    "如果搜索结果中包含标注为「实况」的实时天气数据，请优先采用该数据回答天气问题，并以其为主要依据。"
    "优先采信发布时间较新、与当前时间相符的信息；如果搜索结果没有帮助或彼此矛盾，请明确说明，并给出你的判断。\n\n"
    "联网搜索结果：\n{sources}"
)

TITLE_PROMPT = (
    "请根据用户的第一条消息，为这段对话起一个简短的中文标题（4-14 个字），准确概括主题。"
    "只输出标题文本本身，不要引号、书名号、标点符号或任何前缀。"
)

QUERY_PLAN_PROMPT = (
    "当前时间：{now}。\n"
    "你是搜索查询规划器。请针对用户的问题，生成 1-2 条适合搜索引擎的简洁查询词（中文或英文均可），"
    "用于检索最新、权威的信息。涉及“今天 / 现在 / 最新 / 今年”等时效性问题时，"
    "必须依据上面给出的当前日期与年份，不要臆造或沿用其他日期；必要时在查询词中带上具体日期。\n"
    "只输出一个 JSON 字符串数组，例如 [\"查询1\", \"查询2\"]，不要输出其他任何内容。\n\n"
    "用户问题：{question}"
)


class LLMError(Exception):
    """面向用户展示的模型调用错误。"""


def now_context() -> str:
    now = datetime.now()
    weekday = "一二三四五六日"[now.weekday()]
    return f"{now:%Y-%m-%d %H:%M}（星期{weekday}）"


def chat_system_prompt() -> str:
    return CHAT_SYSTEM + f"\n当前时间：{now_context()}。涉及今天、最新、当前等问题时，请以此时间为准。"


class ReasoningChatOpenAI(ChatOpenAI):
    """langchain-openai 默认会丢弃 delta.reasoning_content，
    这里在分片转换时把它塞进 additional_kwargs，供 LangGraph 的 messages 流式模式读取。"""

    def _convert_chunk_to_generation_chunk(
        self,
        chunk: dict,
        default_chunk_class: type,
        base_generation_info: dict | None,
    ) -> Any:
        generation = super()._convert_chunk_to_generation_chunk(
            chunk, default_chunk_class, base_generation_info
        )
        if generation is None:
            return None
        try:
            choices = chunk.get("choices") or (chunk.get("chunk") or {}).get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                rc = delta.get("reasoning_content") or delta.get("reasoning")
                if rc:
                    msg = generation.message
                    if isinstance(msg, AIMessageChunk):
                        msg.additional_kwargs["reasoning_content"] = rc
        except Exception:
            pass
        return generation


def get_api_key() -> str:
    key = config.api_key()
    if not key:
        raise LLMError(
            f"未找到模型 API Key：请设置环境变量 {config.KEY_ENV}（或 LGCHAT_API_KEY）后重启服务"
        )
    return key


def build_llm(
    model: str,
    *,
    deep_think: bool = False,
    streaming: bool = True,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float = 600.0,
) -> ReasoningChatOpenAI:
    """构造 ChatOpenAI；deep_think 通过 extra_body.enable_thinking 开关推理。"""
    kwargs: dict[str, Any] = {
        "model": model,
        "base_url": config.base_url(),
        "api_key": get_api_key(),
        "streaming": streaming,
        "stream_usage": False,
        "extra_body": {"enable_thinking": bool(deep_think)},
        # 标量超时：新版 openai SDK 底层切换 httpx2，不接受 httpx.Timeout 对象
        "timeout": float(timeout),
        "max_retries": 1,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    return ReasoningChatOpenAI(**kwargs)


def friendly_error(exc: Exception) -> str:
    """把 openai / httpx 异常翻译成可读的中文提示。"""
    if isinstance(exc, LLMError):
        return str(exc)
    status = getattr(exc, "status_code", None)
    detail = ""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("code") or "")
        elif err:
            detail = str(err)
    if not detail:
        msg = getattr(exc, "message", "") or str(exc)
        detail = str(msg)[:300]
    name = type(exc).__name__.lower()
    if status == 401:
        return f"模型服务鉴权失败（401）：请检查 {config.KEY_ENV} 是否有效"
    if status == 429:
        return "模型服务限流或额度不足（429），请稍后再试" + (f"：{detail[:160]}" if detail else "")
    if status == 400:
        return f"模型请求参数错误（400）：{detail[:300] or '未知原因'}"
    if status:
        return f"模型服务返回错误（{status}）：{detail[:300] or '未知错误'}"
    if "timeout" in name or "timeout" in detail.lower():
        return "模型服务响应超时，请稍后重试"
    if "connect" in name or "connection" in detail.lower():
        return f"无法连接模型服务：{detail[:200]}"
    return f"模型调用失败：{detail[:300] or type(exc).__name__}"


# ---------------------------------------------------------------- 模型列表

_models_cache: dict[str, Any] = {"list": [], "at": 0.0}
_models_lock = asyncio.Lock()


def _is_chat_model(mid: str) -> bool:
    low = mid.lower()
    return not any(k in low for k in config.NON_CHAT_KEYWORDS)


async def list_models(force: bool = False) -> list[str]:
    async with _models_lock:
        if not force and _models_cache["list"] and time.time() - _models_cache["at"] < 600:
            return list(_models_cache["list"])
        ids: list[str] = []
        key = config.api_key()
        if key:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    r = await client.get(
                        f"{config.base_url()}/models",
                        headers={"Authorization": f"Bearer {key}"},
                    )
                    if r.status_code == 200:
                        ids = [str(m.get("id")) for m in r.json().get("data", []) if m.get("id")]
            except Exception:
                ids = []
        if ids:
            chat = [i for i in ids if _is_chat_model(i)]
            preferred = [m for m in config.PREFERRED_MODELS if m in chat]
            rest = sorted(i for i in chat if i not in preferred)
            ordered = preferred + rest
        else:
            ordered = list(config.PREFERRED_MODELS)
        _models_cache.update({"list": ordered, "at": time.time()})
        return ordered


async def resolve_model(requested: str | None) -> str:
    models = await list_models()
    if requested and requested in models:
        return requested
    default = config.default_model()
    if default in models:
        return default
    return models[0] if models else default


# ---------------------------------------------------------------- 辅助调用

def _chunk_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in ("text", "text_delta"):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return ""


async def plan_search_queries(question: str, model: str) -> list[str]:
    """让模型结合当前日期规划 1-2 条搜索词；失败时退回原问题。"""
    q = re.sub(r"\s+", " ", question).strip()[:800]
    fallback = [q[:100]] if q else []
    if not q:
        return fallback
    try:
        llm = build_llm(model, deep_think=False, streaming=False, temperature=0.2, max_tokens=200, timeout=20)
        msg = await llm.ainvoke([
            SystemMessage(content="你是一个严谨的搜索查询规划器，只输出 JSON 字符串数组。"),
            HumanMessage(content=QUERY_PLAN_PROMPT.format(question=q, now=now_context())),
        ])
        raw = _chunk_text(msg.content)
        start, end = raw.find("["), raw.rfind("]")
        if start != -1 and end > start:
            arr = json.loads(raw[start:end + 1])
            queries = [
                str(x).strip()[:100]
                for x in arr
                if isinstance(x, (str, int, float)) and str(x).strip()
            ]
            queries = list(dict.fromkeys(queries))[:3]
            if queries:
                return queries
    except Exception:
        pass
    return fallback


def derive_title(content: str) -> str:
    line = (content or "").strip().splitlines()[0] if (content or "").strip() else ""
    line = re.sub(r"[#>*`_\[\]\(\)!~]", " ", line)
    line = re.sub(r"\s+", " ", line).strip()
    if not line:
        return "新对话"
    return line[:24] + ("…" if len(line) > 24 else "")


async def make_title(question: str, model: str) -> str:
    q = re.sub(r"\s+", " ", question).strip()[:600]
    if not q:
        return "新对话"
    try:
        llm = build_llm(model, deep_think=False, streaming=False, temperature=0.3, max_tokens=60, timeout=20)
        msg = await llm.ainvoke([
            SystemMessage(content=TITLE_PROMPT),
            HumanMessage(content=q),
        ])
        raw = _chunk_text(msg.content).strip()
        title = raw.splitlines()[0] if raw else ""
        title = title.strip(" \t\"'“”‘’《》「」『』。.!！?？:：")
        if title:
            return title[:24]
    except Exception:
        pass
    return derive_title(question)


def message_text(msg: BaseMessage) -> str:
    return _chunk_text(msg.content)
