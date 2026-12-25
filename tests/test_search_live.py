"""联网搜索实测：验证天气直连、多引擎结果与网页正文抓取。

运行：python tests/test_search_live.py
"""

import asyncio
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import search  # noqa: E402


async def main():
    weather_sources = await search.gather_sources("今天上海天气怎么样？", ["上海天气 12月25日"])
    print("== 天气查询 ==", len(weather_sources), "sources")
    for i, s in enumerate(weather_sources, 1):
        print(i, s.get("kind") or "web", "|", s["title"][:34], "|", s["url"][:60],
              "| content:", len(s.get("content") or ""))
    assert weather_sources and weather_sources[0].get("kind") == "weather", "weather source missing"
    assert "实况" in weather_sources[0]["snippet"]

    news_sources = await search.gather_sources("最近有哪些重要的科技新闻？", ["2026年12月 科技新闻"])
    print("== 新闻查询 ==", len(news_sources), "sources")
    for i, s in enumerate(news_sources, 1):
        print(i, s.get("kind") or "web", "|", s["title"][:40], "|", s["url"][:60],
              "| content:", len(s.get("content") or ""))
    assert len(news_sources) >= 2, "expected web results"
    print("SEARCH LIVE OK")


if __name__ == "__main__":
    asyncio.run(main())
