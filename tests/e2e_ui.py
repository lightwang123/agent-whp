"""前端端到端测试（需要服务已在 http://127.0.0.1:8010 运行）。

运行：python tests/e2e_ui.py
覆盖：欢迎页 / 联网搜索+深度思考流式渲染 / 刷新后历史恢复 / 普通对话
"""

import os
import sys

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010"
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
os.makedirs(SHOTS, exist_ok=True)
errors: list[str] = []


def shot(page, name):
    page.screenshot(path=os.path.join(SHOTS, name))


def wait_stream_end(page, timeout=240000):
    page.wait_for_selector(".msg.assistant.streaming", timeout=20000)
    page.wait_for_function("() => !document.querySelector('.msg.streaming')", timeout=timeout)
    page.wait_for_timeout(400)


def send_and_wait(page, text, timeout=240000):
    page.fill("#input", text)
    page.click("#sendBtn")
    wait_stream_end(page, timeout)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.on("console", lambda m: errors.append("console.error: " + m.text) if m.type == "error" else None)

    # 1. 欢迎页
    page.goto(BASE, wait_until="networkidle")
    expect(page.locator(".welcome-title")).to_contain_text("LangGraph 助手")
    expect(page.locator("#modelName")).to_have_text("deepseek-v4.1-flash", timeout=10000)
    assert page.locator(".suggestion").count() == 4
    shot(page, "01-welcome.png")
    print("1. welcome ok")

    # 2. 联网搜索 + 深度思考
    page.click("#searchBtn")
    page.click("#thinkBtn")
    assert page.locator("#searchBtn").get_attribute("aria-pressed") == "true"
    assert page.locator("#thinkBtn").get_attribute("aria-pressed") == "true"
    send_and_wait(page, "今天上海的天气怎么样？出门需要注意什么？")
    last = page.locator(".msg.assistant").last
    assert last.locator(".think").count() == 1, "think block should render"
    think_title = last.locator(".think-title").inner_text()
    assert think_title.startswith("已深度思考（用时"), think_title
    assert last.locator(".sources").count() == 1, "sources block should render"
    n_sources = last.locator(".source-item").count()
    assert n_sources >= 1
    reply = last.locator(".md").inner_text()
    assert "上海" in reply, reply[:100]
    cites = last.locator(".md .cite").count()
    page.wait_for_selector(".conv-item.active", timeout=5000)
    print(f"2. search+think ok | {think_title} | sources: {n_sources} | cites: {cites} | reply: {reply[:40]!r}")
    shot(page, "02-search-think.png")

    # 3. 刷新后恢复历史
    page.reload(wait_until="networkidle")
    expect(page.locator(".msg.assistant")).to_have_count(1, timeout=15000)
    restored = page.locator(".msg.assistant").first
    assert restored.locator(".think").count() == 1
    assert restored.locator(".sources").count() == 1
    restored.locator(".think-head").click()
    page.wait_for_timeout(150)
    assert len(restored.locator(".think-body").inner_text().strip()) > 0
    print("3. reload restore ok")

    # 4. 关闭开关后的普通对话（同会话多轮）
    page.click("#searchBtn")
    page.click("#thinkBtn")
    send_and_wait(page, "我刚才问的是哪个城市的天气？只回答城市名。", timeout=180000)
    reply2 = page.locator(".msg.assistant").last.locator(".md").inner_text()
    assert "上海" in reply2, reply2[:80]
    print("4. plain follow-up ok:", reply2.strip()[:30])
    shot(page, "03-multi-turn.png")

    browser.close()

    if errors:
        print("CONSOLE/PAGE ERRORS:")
        for e in errors:
            print("  ", e)
        raise SystemExit(1)
    print("E2E UI OK")
