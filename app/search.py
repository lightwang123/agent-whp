import asyncio
import base64
import ipaddress
import json
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
}

# 引擎顺序：中文场景头条 / 360 / 百度结果最好；各引擎有独立的失败冷却与结果缓存，
# 某个引擎被验证码拦截后会冷却一段时间，自动切到下一个可用引擎。
_ENGINE_COOLDOWN_SEC = {
    "toutiao": 180, "so360": 180, "baidu": 240, "mso360": 240,
    "bing_news": 120, "ddg": 240, "bing": 120,
}
_engine_cooldown: dict[str, float] = {}
_CACHE_TTL = 600
_search_cache: dict[str, tuple[float, list[dict]]] = {}
_weather_cache: dict[str, tuple[float, dict]] = {}


def _clean(text: str) -> str:
    s = re.sub(r"\s+", " ", text or "").strip()
    # 搜索引擎会在中文词之间插入空格做高亮，合并掉
    s = re.sub(r"(?<=[\u4e00-\u9fff，。；：、])\s+(?=[\u4e00-\u9fff，。；：、])", "", s)
    return s


def _norm_url(url: str) -> str:
    try:
        p = urlparse(url)
        host = p.netloc.lower().replace("www.", "")
        path = p.path.rstrip("/")
        qs = []
        for k, v in parse_qs(p.query).items():
            kl = k.lower()
            if kl.startswith(("utm_", "spm")) or kl in ("from", "fr", "src", "ref", "source"):
                continue
            qs.append((k, v[0]))
        qs.sort()
        return urlunparse(("", host, path, "", urlencode(qs), ""))
    except Exception:
        return url.split("#")[0].rstrip("/").lower()


def _cache_get(cache: dict, key: str):
    item = cache.get(key)
    if item and time.time() - item[0] < _CACHE_TTL:
        return item[1]
    cache.pop(key, None)
    return None


def _cache_put(cache: dict, key: str, value) -> None:
    if len(cache) >= 200:
        for k in list(cache)[:50]:
            cache.pop(k, None)
    cache[key] = (time.time(), value)


def _is_blocked_page(text: str) -> bool:
    head = (text or "")[:6000]
    for kw in ("访问异常", "安全验证", "验证码", "captcha", "anomaly", "challenge"):
        if kw in head.lower():
            return True
    return False


_JS_REDIRECT_RE = re.compile(
    r'location\.replace\(\s*["\']([^"\']+)["\']|URL\s*=\s*["\']?([^"\'>\s]+)'
)


def _js_redirect_target(html: str) -> str:
    m = _JS_REDIRECT_RE.search((html or "")[:4000])
    if m:
        target = (m.group(1) or m.group(2) or "").strip()
        if target.startswith(("http://", "https://")):
            return target
    return ""


def _is_public_url(url: str) -> bool:
    """只允许抓取公网 http(s) 地址，避免访问回环 / 内网 / 链路本地地址（SSRF）。"""
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https"):
            return False
        host = (p.hostname or "").strip("[]").lower()
        if not host:
            return False
        if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
            return False
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return True
        return ip.is_global
    except Exception:
        return False


# ---------------------------------------------------------------- 头条搜索

async def _toutiao(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get("https://so.toutiao.com/search", params={"keyword": query, "pd": "synthesis"})
    if r.status_code != 200 or len(r.text) < 50000 or _is_blocked_page(r.text):
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    for div in soup.select("div.result-content"):
        raw = div.get("cr-params")
        title, url = "", ""
        if raw:
            try:
                params = json.loads(raw)
                title = params.get("title") or ""
                url = params.get("url") or ""
            except Exception:
                pass
        # toutiao 的跳转链接里 h5_url 参数携带真实地址
        if url and "h5_url=" in url:
            try:
                real = parse_qs(urlparse(url).query).get("h5_url", [""])[0]
                if real.startswith(("http://", "https://")):
                    url = unquote(real)
            except Exception:
                pass
        if not title:
            a = div.select_one("a[class*='title'], h3, a")
            title = a.get_text(" ", strip=True) if a else ""
        if not title or not url.startswith(("http://", "https://")):
            continue
        title = _clean(title)
        text = _clean(div.get_text(" ", strip=True))
        if text.startswith(title):
            text = text[len(title):].lstrip(" -|·:：")
        elif title and title in text:
            text = text.replace(title, "", 1).lstrip(" -|·:：")
        out.append({"title": title, "url": url, "snippet": text[:420]})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 必应资讯 RSS（时效性查询补充最新新闻）

async def _bing_news(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get("https://www.bing.com/news/search", params={"q": query, "format": "rss"})
    if r.status_code != 200 or "rss" not in r.text[:400].lower():
        return []
    try:
        root = ET.fromstring(r.content)
    except Exception:
        return []
    out: list[dict] = []
    for it in root.findall(".//item"):
        title = _clean(it.findtext("title") or "")
        link = (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        # apiclick.aspx?...&url=<真实地址>
        try:
            real = parse_qs(urlparse(link).query).get("url", [""])[0]
            if real.startswith(("http://", "https://")):
                link = real
        except Exception:
            pass
        desc = _clean(it.findtext("description") or "")
        pub = (it.findtext("pubDate") or "").strip()
        if pub:
            desc = (desc + f"（发布时间：{pub}）").strip()
        out.append({"title": title, "url": link, "snippet": desc[:420]})
        if len(out) >= limit:
            break
    return out


_TIME_SENSITIVE_RE = re.compile(
    r"今天|今日|明天|昨天|现在|目前|实时|最新|最近|今年|新闻|发布|公布|消息|"
    r"天气|气温|温度|价格|利率|股价|汇率|油价|金价|政策|数据|比赛|赛事|排名|榜单|"
    r"20\d\d|news|latest|today|price|update|release",
    re.I,
)


def _looks_time_sensitive(query: str) -> bool:
    return bool(_TIME_SENSITIVE_RE.search(query or ""))


# ---------------------------------------------------------------- 百度（首选）

async def _resolve_baidu_link(client: httpx.AsyncClient, url: str) -> str:
    try:
        r = await client.get(url, headers={"Referer": "https://www.baidu.com/"})
        target = _js_redirect_target(r.text)
        if target:
            return target
    except Exception:
        pass
    return ""


async def _baidu(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get(
        "https://www.baidu.com/s",
        params={"wd": query, "ie": "utf-8"},
        headers={"Referer": "https://www.baidu.com/"},
    )
    if r.status_code != 200 or len(r.text) < 50000 or _is_blocked_page(r.text):
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    seen: set[str] = set()
    for div in soup.select("div.result, div.c-container"):
        a = div.select_one("h3 a")
        if not a:
            continue
        title = _clean(a.get_text(" ", strip=True))
        if not title:
            continue
        url = (div.get("mu") or a.get("mu") or "").strip()
        if not url.startswith("http"):
            inner = div.select_one("[mu]")
            if inner and (inner.get("mu") or "").startswith("http"):
                url = inner.get("mu") or ""
        if not url.startswith("http"):
            href = (a.get("href") or "").strip()
            if href.startswith("http") and "baidu.com/link" not in href:
                url = href
            elif "baidu.com/link" in href:
                url = await _resolve_baidu_link(client, href)
        if not url.startswith("http"):
            continue
        key = _norm_url(url)
        if key in seen:
            continue
        seen.add(key)

        snippet = ""
        for sel in (".c-abstract", '[class*="content-right"]', '[class*="c-line-clamp"]', ".c-span-last"):
            node = div.select_one(sel)
            if node:
                txt = _clean(node.get_text(" ", strip=True))
                if len(txt) > 6:
                    snippet = txt
                    break
        if not snippet:
            full = _clean(div.get_text(" ", strip=True))
            if full.startswith(title):
                full = full[len(title):].lstrip(" -|·")
            snippet = full
        snippet = re.sub(r"\s*百度快照\s*$", "", snippet).strip()
        out.append({"title": title, "url": url, "snippet": snippet[:420]})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 360 搜索（网页版 + 移动版）

async def _resolve_so_link(client: httpx.AsyncClient, url: str) -> str:
    """360 的 so.com/link?m=... 是 JS 跳转页，从其 HTML 中提取真实目标地址。"""
    try:
        r = await client.get(url)
        target = _js_redirect_target(r.text)
        if target:
            return target
    except Exception:
        pass
    return url


async def _so360(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get("https://www.so.com/s", params={"q": query})
    if r.status_code != 200 or len(r.text) < 30000 or _is_blocked_page(r.text):
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    for li in soup.select("li.res-list"):
        a = li.select_one("h3 a")
        if not a:
            continue
        href = (a.get("data-mdurl") or a.get("href") or "").strip()
        if "so.com/link" in href:
            href = await _resolve_so_link(client, href)
        if not href.startswith(("http://", "https://")):
            continue
        title = _clean(a.get_text(" ", strip=True))
        full = _clean(li.get_text(" ", strip=True))
        if full.startswith(title):
            full = full[len(title):].lstrip(" -|·")
        snippet = re.sub(r"\s*反馈\s*$", "", full)
        # 去掉末尾孤立的来源域名（如 “www.weather.com.cn”）
        snippet = re.sub(r"\s+(?:www\.)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?\s*$", "", snippet).strip()
        out.append({"title": title, "url": href, "snippet": snippet[:420]})
        if len(out) >= limit:
            break
    return out


async def _mso360(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get("https://m.so.com/s", params={"q": query})
    if r.status_code != 200 or len(r.text) < 20000 or _is_blocked_page(r.text):
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    for div in soup.select("div.res-list"):
        h3 = div.select_one("h3.res-title")
        if h3:
            title = _clean(h3.get_text(" ", strip=True))
            a = div.select_one("a.alink") or div.select_one("a[href]")
            href = (a.get("href") or "") if a else ""
            url = ""
            if "m.so.com/jump" in href:
                url = unquote(parse_qs(urlparse(href).query).get("u", [""])[0])
            if not url.startswith("http"):
                url = (div.get("data-pcurl") or "").strip()
            node = div.select_one(".summary") or div.select_one(".res-con") or div
            snippet = _clean(node.get_text(" ", strip=True))
            if snippet.startswith(title):
                snippet = snippet[len(title):].lstrip(" -|·")
        else:
            # 天气卡片等富媒体结构：锚点带 data-mdurl
            a2 = div.select_one("a[data-mdurl]")
            if not a2:
                continue
            url = (a2.get("data-mdurl") or "").strip()
            title = _clean(a2.get_text(" ", strip=True))[:64]
            snippet = _clean(div.get_text(" ", strip=True))
        if not url.startswith(("http://", "https://")) or "so.com/jump" in url:
            continue
        out.append({"title": title or snippet[:40], "url": url, "snippet": snippet[:420]})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- DuckDuckGo（回退）

async def _ddg(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get(
        "https://html.duckduckgo.com/html/",
        params={"q": query, "kl": "zh-cn"},
    )
    if r.status_code != 200 or "anomaly" in r.text.lower()[:3000]:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    for res in soup.select(".result"):
        classes = res.get("class") or []
        if any("ad" in c for c in classes):
            continue
        a = res.select_one(".result__a")
        if not a:
            continue
        href = a.get("href", "")
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [""])[0])
        href = href.strip()
        if not href.startswith(("http://", "https://")):
            continue
        sn = res.select_one(".result__snippet")
        out.append({
            "title": _clean(a.get_text(" ", strip=True)),
            "url": href,
            "snippet": _clean(sn.get_text(" ", strip=True) if sn else "")[:420],
        })
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- Bing（最后回退）

def _decode_bing_url(href: str) -> str:
    if "bing.com/ck/a" in href:
        try:
            u = parse_qs(urlparse(href).query).get("u", [""])[0]
            if u.startswith("a1"):
                b = u[2:]
                b += "=" * (-len(b) % 4)
                return base64.urlsafe_b64decode(b).decode("utf-8", "ignore")
        except Exception:
            pass
    return href


async def _bing(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    r = await client.get(
        "https://www.bing.com/search",
        params={"q": query, "setlang": "zh-hans", "mkt": "zh-CN"},
    )
    if r.status_code != 200:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out: list[dict] = []
    for item in soup.select("li.b_algo"):
        a = item.select_one("h2 a")
        if not a or not a.get("href"):
            continue
        p = item.select_one(".b_caption p") or item.select_one("p")
        out.append({
            "title": _clean(a.get_text(" ", strip=True)),
            "url": _decode_bing_url(a["href"].strip()),
            "snippet": _clean(p.get_text(" ", strip=True) if p else "")[:420],
        })
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 实时天气（Open-Meteo，免密钥）

WMO_CODES = {
    0: "晴", 1: "晴间少云", 2: "多云", 3: "阴",
    45: "雾", 48: "冻雾",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "小阵雨", 81: "阵雨", 82: "强阵雨",
    85: "小阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴小冰雹", 99: "强雷阵雨伴冰雹",
}
WIND_DIRS = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]

WEATHER_RE = re.compile(
    r"天气|气温|温度|下雨|降雨|降雪|下雪|刮风|风力|weather|forecast|temperature", re.I
)
_TIME = (
    r"(?:今天|明天|昨天|今日|明日|现在|目前|实时|最近|未来几天|这周|本周|周末|"
    r"周[一二三四五六日天]|\d{4}年\d{1,2}月\d{1,2}[日号]|\d{1,2}月\d{1,2}[日号]|\d{4}年(?:\d{1,2}月)?)"
)
_WEATHER_TAIL = r"(?:天气预报|天气|气温|温度|下雨|降雨|降雪|下雪|刮风|风力)"
_PLACE_NOISE = (
    "今天", "明天", "昨天", "今日", "明日", "现在", "目前", "实时", "最近",
    "这里", "那里", "本地", "当地", "一下", "什么", "情况", "怎么样",
)


def _clean_place(raw: str) -> str:
    place = raw
    # 反复剥离开头口语化动词（“帮我查一下”“请问”“看看”…）
    place = re.sub(
        r"^(?:请问|帮我|帮忙|查一下|查询|查一查|查查|看一下|看看|告诉我|想知道|了解一下|知道|一下|查|看|下|的)+",
        "", place,
    )
    # 去掉尾部的“的/今天/明天…”等时间词
    place = re.sub(r"(?:的|今天|明天|昨天|今日|明日|现在|目前|实时|最近)+$", "", place)
    return place.strip()


def _clean_en_place(raw: str) -> str | None:
    place = raw.strip(" ?.,")
    place = re.sub(r"^(?:the|what\s+is|what's|how\s+is)\s+", "", place, flags=re.I)
    place = re.sub(
        r"(?:\s+(?:weather|forecast|temperature|today|tomorrow|tonight|now|this week|this weekend))+$",
        "", place, flags=re.I,
    ).strip(" ?.,")
    return place or None


def extract_weather_place(question: str) -> str | None:
    if not question or not WEATHER_RE.search(question):
        return None
    q = _clean(question)
    m = re.search(
        rf"(?:{_TIME})?\s*([\u4e00-\u9fff]{{2,6}}?)(?:省|市)?\s*(?:{_TIME})*\s*(?:会|有|要)?\s*{_WEATHER_TAIL}",
        q,
    )
    if m:
        place = _clean_place(m.group(1))
        if place and place not in _PLACE_NOISE and not WEATHER_RE.fullmatch(place):
            return place
    m = re.search(
        r"(?:weather|forecast|temperature)\s+(?:in|for|of)\s+([A-Za-z][A-Za-z .'-]{1,30})",
        q, re.I,
    )
    if m:
        return _clean_en_place(m.group(1))
    m = re.search(r"([A-Za-z][A-Za-z .'-]{1,30})\s+(?:weather|forecast|temperature)", q, re.I)
    if m:
        return _clean_en_place(m.group(1))
    return None


def _weather_text(code) -> str:
    try:
        return WMO_CODES.get(int(code), f"天气代码 {code}")
    except (TypeError, ValueError):
        return "未知"


def _wind_dir(deg) -> str:
    try:
        return WIND_DIRS[int((float(deg) % 360 + 22.5) // 45) % 8]
    except (TypeError, ValueError):
        return ""


async def weather_lookup(question: str) -> dict | None:
    """识别天气类问题并从 Open-Meteo 获取实况与 3 天预报，返回可注入上下文的来源条目。"""
    place = extract_weather_place(question)
    if not place:
        return None
    cached = _cache_get(_weather_cache, place)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers=HEADERS) as client:
            g = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": place, "language": "zh", "count": 1},
            )
            if g.status_code != 200:
                return None
            results = g.json().get("results") or []
            if not results:
                return None
            geo = results[0]
            f = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "current": (
                        "temperature_2m,apparent_temperature,relative_humidity_2m,"
                        "weather_code,wind_speed_10m,wind_direction_10m,wind_gusts_10m"
                    ),
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max,wind_speed_10m_max"
                    ),
                    "timezone": "auto",
                    "forecast_days": 3,
                },
            )
            if f.status_code != 200:
                return None
            data = f.json()
    except Exception:
        return None

    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    if not cur or not daily:
        return None

    def at(arr, i):
        try:
            return arr[i]
        except Exception:
            return None

    name = geo.get("name") or place
    region = geo.get("admin1") or geo.get("country") or ""
    lines = [f"地点：{name}" + (f"（{region}）" if region else "")]
    lines.append(
        f"实况（{str(cur.get('time', '')).replace('T', ' ')} 当地时间）：{_weather_text(cur.get('weather_code'))}，"
        f"气温 {cur.get('temperature_2m')}℃，体感 {cur.get('apparent_temperature')}℃，"
        f"相对湿度 {cur.get('relative_humidity_2m')}%，"
        f"{_wind_dir(cur.get('wind_direction_10m'))}风 {cur.get('wind_speed_10m')} km/h，"
        f"阵风 {cur.get('wind_gusts_10m')} km/h。"
    )
    labels = ["今天", "明天", "后天"]
    times = daily.get("time") or []
    for i in range(min(3, len(times))):
        lines.append(
            f"{labels[i]}（{times[i]}）：{_weather_text(at(daily.get('weather_code') or [], i))}，"
            f"气温 {at(daily.get('temperature_2m_min') or [], i)}~{at(daily.get('temperature_2m_max') or [], i)}℃，"
            f"降水概率 {at(daily.get('precipitation_probability_max') or [], i)}%，"
            f"最大风速 {at(daily.get('wind_speed_10m_max') or [], i)} km/h。"
        )
    result = {
        "title": f"{name}实时天气与未来 3 天预报（Open-Meteo 实况数据）",
        "url": "https://open-meteo.com/",
        "snippet": "\n".join(lines),
        "kind": "weather",
    }
    _cache_put(_weather_cache, place, result)
    return result


# ---------------------------------------------------------------- 对外接口

_ENGINES = (
    ("toutiao", _toutiao),
    ("so360", _so360),
    ("baidu", _baidu),
    ("mso360", _mso360),
    ("bing_news", _bing_news),
    ("ddg", _ddg),
    ("bing", _bing),
)


async def search_one(query: str, limit: int = 6) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    cached = _cache_get(_search_cache, query)
    if cached is not None:
        return cached[:limit]
    collected: list[dict] = []
    seen: set[str] = set()
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=HEADERS) as client:
        now = time.time()
        for name, engine in _ENGINES:
            if _engine_cooldown.get(name, 0) > now:
                continue
            try:
                results = await engine(client, query, limit)
            except Exception:
                results = []
            if results:
                _engine_cooldown.pop(name, None)
                for item in results:
                    key = _norm_url(item["url"])
                    if key in seen:
                        continue
                    seen.add(key)
                    collected.append(item)
                # 结果足够就不打扰后续引擎，减少触发反爬的概率
                if len(collected) >= min(3, limit):
                    break
            else:
                # 该引擎本次无结果（或被拦截），冷却一段时间后再尝试
                _engine_cooldown[name] = time.time() + _ENGINE_COOLDOWN_SEC.get(name, 180)
    if collected:
        _cache_put(_search_cache, query, collected[:limit])
        return collected[:limit]
    return []


_NEWS_STOP_RE = re.compile(
    r"^(?:20\d\d年?|\d{1,2}月|\d{1,2}[日号]|今天|今日|明天|昨天|现在|目前|最新|实时|最近|"
    r"天气|气温|温度|预报|怎么样|怎样|是什么|多少|请问|查询|一下|的)$"
)


def _news_entity_tokens(query: str) -> list[str]:
    tokens = [t for t in re.split(r"[\s，,。？?！!、]+", query or "") if t]
    cleaned: list[str] = []
    for t in tokens:
        t2 = re.sub(r"(?:20\d\d年|\d{1,2}月|\d{1,2}[日号])", "", t).strip()
        if t2 and not _NEWS_STOP_RE.match(t2):
            cleaned.append(t2)
    return cleaned


def _news_relevant(query: str, item: dict) -> bool:
    tokens = _news_entity_tokens(query)
    if not tokens:
        return True
    hay = (item.get("title", "") + " " + item.get("snippet", "")).lower()
    return any(tok.lower() in hay for tok in tokens)


async def _news_for(queries: list[str]) -> list[dict]:
    """时效性查询补充几条必应资讯（带发布时间），结果同样走缓存。"""
    ts_queries = [q for q in queries if _looks_time_sensitive(q)][:1]
    if not ts_queries:
        return []
    key = "news:" + ts_queries[0]
    cached = _cache_get(_search_cache, key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers=HEADERS) as client:
            results = await _bing_news(client, ts_queries[0], 6)
    except Exception:
        results = []
    results = [it for it in results if _news_relevant(ts_queries[0], it)][:3]
    if results:
        _cache_put(_search_cache, key, results)
    return results


async def web_search(queries: list[str], per_query: int = 6, total: int = 8) -> list[dict]:
    queries = [q for q in (queries or []) if (q or "").strip()][:3]
    if not queries:
        return []
    tasks = [search_one(q, per_query) for q in queries]
    tasks.append(_news_for(queries))
    all_batches = await asyncio.gather(*tasks, return_exceptions=True)
    batches = all_batches[:-1]
    news = all_batches[-1] if isinstance(all_batches[-1], list) else []

    merged: list[dict] = []
    seen: set[str] = set()

    def add(item: dict, cap: int) -> bool:
        key = _norm_url(item["url"])
        if key in seen:
            return False
        seen.add(key)
        merged.append(item)
        return len(merged) >= cap

    max_len = max((len(b) for b in batches if isinstance(b, list)), default=0)
    for i in range(max_len):
        for batch in batches:
            if not isinstance(batch, list) or i >= len(batch):
                continue
            if add(batch[i], total):
                return merged
    # 常规结果不足或时效性查询：补充最新的资讯结果
    for item in news:
        if len(merged) >= total:
            break
        add(item, total)
    return merged[:total]


# ---------------------------------------------------------------- 网页正文抓取（增强回答依据）

_PAGE_MAX_BYTES = 600_000
_PAGE_TEXT_LIMIT = 1800
_PAGE_TIMEOUT = 6.0


def _extract_page_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()
    node = soup.select_one("article") or soup.select_one("main") or soup.body or soup
    lines = [ln.strip() for ln in node.get_text("\n", strip=True).splitlines() if ln.strip()]
    text = _clean(" ".join(lines))
    return text[:_PAGE_TEXT_LIMIT]


async def _fetch_page(client: httpx.AsyncClient, url: str) -> str:
    if not _is_public_url(url):
        return ""
    try:
        async with client.stream("GET", url, timeout=_PAGE_TIMEOUT) as r:
            if r.status_code != 200:
                return ""
            if not _is_public_url(str(r.url)):
                return ""
            ctype = (r.headers.get("content-type") or "").lower()
            if ctype and not any(k in ctype for k in ("html", "text", "xml")):
                return ""
            raw = b""
            async for chunk in r.aiter_bytes():
                raw += chunk
                if len(raw) >= _PAGE_MAX_BYTES:
                    break
            charset = r.charset_encoding
        html = ""
        for enc in (charset, "utf-8", "gb18030"):
            if not enc:
                continue
            try:
                html = raw.decode(enc)
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if not html:
            html = raw.decode("utf-8", errors="ignore")
        return _extract_page_text(html)
    except Exception:
        return ""


async def enrich_pages(sources: list[dict], top_n: int = 3) -> list[dict]:
    """尽力抓取前几条搜索结果的网页正文，失败不影响整体流程。"""
    targets = [
        s for s in sources
        if s.get("kind") != "weather" and (s.get("url") or "").startswith(("http://", "https://"))
    ][:top_n]
    if not targets:
        return sources
    async with httpx.AsyncClient(timeout=10, follow_redirects=True, headers=HEADERS) as client:
        texts = await asyncio.gather(
            *(_fetch_page(client, s["url"]) for s in targets), return_exceptions=True
        )
    for item, text in zip(targets, texts):
        if isinstance(text, str) and len(text) >= 120:
            item["content"] = text
    return sources


async def gather_sources(question: str, queries: list[str], per_query: int = 6, total: int = 8) -> list[dict]:
    """并行获取实时天气（如适用）与网页搜索，再补充前几条网页正文。"""
    weather_task = asyncio.create_task(weather_lookup(question))
    try:
        web_results = await web_search(queries, per_query=per_query, total=total)
    except Exception:
        web_results = []
    try:
        weather = await asyncio.wait_for(weather_task, timeout=12)
    except Exception:
        weather = None
    sources: list[dict] = ([weather] if weather else []) + web_results
    sources = sources[: total + 1]
    return await enrich_pages(sources, top_n=3)
