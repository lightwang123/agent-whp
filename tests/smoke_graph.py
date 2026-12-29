"""LangGraph 核心冒烟测试：直连真实模型，验证流式 reasoning/content 与多轮记忆。

需要可用的 PostgreSQL（默认 docker compose 的 postgres 服务；
可用环境变量 LGCHAT_DATABASE_URL 指定连接串）。
运行：python tests/smoke_graph.py
"""

import asyncio
import pathlib
import sys
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessageChunk, HumanMessage  # noqa: E402

from app.graph import graphs  # noqa: E402


def base_input(question: str, **kw):
    data = {
        "messages": [HumanMessage(content=question)],
        "model": "deepseek-v4.1-flash",
        "deep_think": False,
        "search_enabled": False,
        "question": question,
        "queries": [],
        "sources": [],
        "answer": "",
        "reasoning": "",
    }
    data.update(kw)
    return data


async def run_turn(cfg, question: str, **kw):
    reasoning, content, customs = [], [], []
    async for mode, data in graphs.graph.astream(base_input(question, **kw), cfg, stream_mode=["messages", "custom"]):
        if mode == "custom":
            customs.append(data)
        else:
            chunk, meta = data
            node = (meta or {}).get("langgraph_node")
            if not isinstance(chunk, AIMessageChunk):
                continue
            rc = (chunk.additional_kwargs or {}).get("reasoning_content")
            if node == "generate":
                if rc:
                    reasoning.append(str(rc))
                elif chunk.content:
                    content.append(str(chunk.content))
    return "".join(reasoning), "".join(content), customs


async def main():
    await graphs.start()
    thread_id = f"smoke-{uuid.uuid4().hex[:8]}"
    try:
        cfg = {"configurable": {"thread_id": thread_id}}
        r, c, customs = await run_turn(cfg, "9.11 和 9.8 哪个大？先简要推理再给出一个数字。", deep_think=True)
        print("turn1 reasoning chunks:", len(r), "chars:", len(r))
        print("turn1 content chars:", len(c), "->", c.replace("\n", " ")[:60])
        print("turn1 customs:", [x.get("type") for x in customs])
        state = await graphs.graph.aget_state(cfg)
        vals = state.values
        print("state messages:", len(vals.get("messages", [])), "answer chars:", len(vals.get("answer", "")),
              "reasoning chars:", len(vals.get("reasoning", "")))
        assert len(vals.get("messages", [])) == 2, "checkpoint should keep user+assistant"
        assert c.strip(), "empty answer"

        r2, c2, _ = await run_turn(cfg, "我刚才问的是什么问题？只回答原问题的核心内容。")
        print("turn2 reasoning chars:", len(r2), "content:", c2.replace("\n", " ")[:80])
        state2 = await graphs.graph.aget_state(cfg)
        print("state2 messages:", len(state2.values.get("messages", [])))
        assert len(state2.values.get("messages", [])) == 4

        # 重置记忆并重新播种（模拟编辑/重新生成）
        await graphs.reset_thread(thread_id, [{"role": "user", "content": "记住暗号是蓝色"}])
        r3, c3, _ = await run_turn(cfg, "暗号是什么颜色？只回答颜色。")
        print("turn3 content:", c3.replace("\n", " ")[:60])
        state3 = await graphs.graph.aget_state(cfg)
        print("state3 messages:", len(state3.values.get("messages", [])))
        assert len(state3.values.get("messages", [])) == 3
        print("SMOKE OK")
    finally:
        await graphs.delete_thread(thread_id)
        await graphs.stop()


if __name__ == "__main__":
    asyncio.run(main())
