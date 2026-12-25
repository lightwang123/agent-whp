"""端到端 API 冒烟测试（需要先启动服务）。

运行：python tests/api_smoke.py [base_url]
覆盖：模型列表 / 对话 CRUD / 联网+深度思考 SSE / 多轮记忆 / 重新生成 / 编辑 / 删除
"""

import asyncio
import json
import sys

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010").rstrip("/")


async def chat(client: httpx.AsyncClient, cid: str, payload: dict) -> list[dict]:
    events: list[dict] = []
    async with client.stream("POST", f"{BASE}/api/conversations/{cid}/chat", json=payload, timeout=300) as resp:
        assert resp.status_code == 200, await resp.aread()
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data:
                continue
            ev = json.loads(data)
            events.append(ev)
            t = ev.get("type")
            if t in ("done", "error"):
                print(f"  <- {t} error={ev.get('message', {}).get('error') if t == 'done' else ev.get('message')}")
            elif t == "custom":
                pass
    return events


async def main():
    async with httpx.AsyncClient() as client:
        # 1. 模型列表
        r = await client.get(f"{BASE}/api/models", timeout=30)
        r.raise_for_status()
        models = r.json()
        print("models:", len(models["models"]), "default:", models["default"], "has_key:", models["has_key"])
        assert models["models"] and models["has_key"]

        # 2. 新建对话
        r = await client.post(f"{BASE}/api/conversations", json={"model": models["default"]}, timeout=30)
        r.raise_for_status()
        cid = r.json()["id"]
        print("conversation:", cid)

        # 3. 联网搜索 + 深度思考
        print("== turn1: 联网搜索 + 深度思考 ==")
        events = await chat(client, cid, {
            "content": "今天上海的天气怎么样？出门需要注意什么？",
            "model": models["default"], "deep_think": True, "search": True,
        })
        types = [e["type"] for e in events]
        print("  event types:", sorted(set(types)), "total:", len(types))
        for need in ("start", "status", "search_queries", "sources", "reasoning", "content", "done"):
            assert need in types, f"missing event {need}"
        queries = next(e["queries"] for e in events if e["type"] == "search_queries")
        sources = next(e["sources"] for e in events if e["type"] == "sources")
        answer = "".join(e["delta"] for e in events if e["type"] == "content")
        reasoning = "".join(e["delta"] for e in events if e["type"] == "reasoning")
        done = next(e for e in events if e["type"] == "done")
        print("  queries:", queries)
        print("  sources:", len(sources), "| reasoning chars:", len(reasoning), "| answer chars:", len(answer))
        print("  answer head:", answer.replace("\n", " ")[:110])
        assert queries and sources, "search produced nothing"
        assert len(reasoning) > 20, "deep thinking produced no reasoning"
        assert len(sources) >= 1 and "weather" in [s.get("kind") for s in sources], "weather source missing"
        assert answer.strip() and done["message"]["content"].strip()
        assert done["message"]["reasoning"], "reasoning not persisted"

        # 4. 多轮记忆（不联网、不深度思考）
        print("== turn2: 多轮记忆 ==")
        events2 = await chat(client, cid, {
            "content": "我刚才问的是哪个城市的天气？只回答城市名。",
            "model": models["default"], "deep_think": False, "search": False,
        })
        answer2 = "".join(e["delta"] for e in events2 if e["type"] == "content")
        print("  answer2:", answer2.replace("\n", " ")[:80])
        assert "上海" in answer2, "multi-turn memory lost"

        r = await client.get(f"{BASE}/api/conversations/{cid}", timeout=30)
        data = r.json()
        print("  messages in db:", len(data["messages"]), "title:", data["conversation"]["title"])
        assert len(data["messages"]) == 4
        assert data["messages"][1]["reasoning"] and data["messages"][1]["sources"]

        # 5. 重新生成最后一条回答
        print("== turn3: 重新生成 ==")
        last_assistant = data["messages"][-1]
        events3 = await chat(client, cid, {
            "content": "", "model": models["default"], "deep_think": False, "search": False,
            "mode": "regenerate", "message_id": last_assistant["id"],
        })
        done3 = next(e for e in events3 if e["type"] == "done")
        print("  regenerated answer:", done3["message"]["content"].replace("\n", " ")[:80])
        r = await client.get(f"{BASE}/api/conversations/{cid}", timeout=30)
        msgs = r.json()["messages"]
        print("  messages after regenerate:", len(msgs))
        assert len(msgs) == 4 and msgs[-1]["id"] != last_assistant["id"]

        # 6. 编辑第一条用户消息（应截断之后的全部消息）
        print("== turn4: 编辑 ==")
        first_user = msgs[0]
        events4 = await chat(client, cid, {
            "content": "记住暗号是蓝色，只回答：已记住",
            "model": models["default"], "deep_think": False, "search": False,
            "mode": "edit", "message_id": first_user["id"],
        })
        done4 = next(e for e in events4 if e["type"] == "done")
        print("  edited answer:", done4["message"]["content"].replace("\n", " ")[:80])
        r = await client.get(f"{BASE}/api/conversations/{cid}", timeout=30)
        msgs = r.json()["messages"]
        print("  messages after edit:", len(msgs))
        assert len(msgs) == 2 and msgs[0]["content"].startswith("记住暗号")

        # 编辑后图记忆也应回滚：继续追问暗号
        events5 = await chat(client, cid, {
            "content": "暗号是什么颜色？只回答颜色。",
            "model": models["default"], "deep_think": False, "search": False,
        })
        answer5 = "".join(e["delta"] for e in events5 if e["type"] == "content")
        print("  follow-up answer:", answer5.replace("\n", " ")[:60])
        assert "蓝" in answer5

        # 7. 导出 & 删除
        r = await client.get(f"{BASE}/api/conversations/{cid}/export", timeout=30)
        assert r.status_code == 200 and "记住暗号" in r.text
        r = await client.delete(f"{BASE}/api/conversations/{cid}", timeout=30)
        assert r.status_code == 200
        r = await client.get(f"{BASE}/api/conversations/{cid}", timeout=30)
        assert r.status_code == 404
        print("  export + delete ok")

        # 8. 首页
        r = await client.get(f"{BASE}/", timeout=30)
        assert r.status_code == 200 and "LangGraph Chat" in r.text
        print("API SMOKE OK")


if __name__ == "__main__":
    asyncio.run(main())
