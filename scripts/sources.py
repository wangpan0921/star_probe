"""Source definitions and fetchers.

Each fetcher returns a list of dicts with keys:
    type:         blog | paper | repo | video
    title:        str
    url:          str
    source:       str   (human readable)
    description:  str   (raw text used by the summarizer)
    published_at: str   (ISO8601 if known, else "")

Add or remove entries in SOURCES below to customize the feed.
"""
from __future__ import annotations

import html
import re
import time
from datetime import datetime, timezone
from typing import Callable, Iterable

import feedparser  # type: ignore
import requests
from dateutil import parser as date_parser  # type: ignore

USER_AGENT = "star-probe/1.0 (+https://github.com/) python-requests"
HTTP_TIMEOUT = 20


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_dt(value: str) -> str:
    if not value:
        return ""
    try:
        dt = date_parser.parse(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return ""


def _struct_time_to_iso(t) -> str:
    if not t:
        return ""
    try:
        return datetime.fromtimestamp(time.mktime(t), tz=timezone.utc).isoformat()
    except Exception:
        return ""


def _http_get(url: str, **kwargs) -> requests.Response:
    headers = kwargs.pop("headers", {}) or {}
    headers.setdefault("User-Agent", USER_AGENT)
    return requests.get(url, headers=headers, timeout=HTTP_TIMEOUT, **kwargs)


# ---------------------------------------------------------------------------
# Generic RSS / Atom (covers blogs and YouTube channel feeds)
# ---------------------------------------------------------------------------

def fetch_rss(url: str, source_name: str, kind: str, limit: int = 8) -> list[dict]:
    feed = feedparser.parse(url, agent=USER_AGENT)
    items: list[dict] = []
    for entry in feed.entries[:limit]:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue
        desc = entry.get("summary") or entry.get("description") or ""
        # YouTube media:description tends to live here
        if not desc and "media_description" in entry:
            desc = entry.get("media_description", "")
        items.append(
            {
                "type": kind,
                "title": title,
                "url": link,
                "source": source_name,
                "description": _strip_html(desc),
                "published_at": _struct_time_to_iso(entry.get("published_parsed"))
                or _struct_time_to_iso(entry.get("updated_parsed"))
                or _parse_dt(entry.get("published") or entry.get("updated") or ""),
            }
        )
    return items


# ---------------------------------------------------------------------------
# ArXiv (papers)
# ---------------------------------------------------------------------------

def fetch_arxiv(category: str, limit: int = 8) -> list[dict]:
    """Latest submissions in a category, e.g. 'cs.AI', 'cs.LG', 'cs.CL'."""
    api = (
        "http://export.arxiv.org/api/query"
        f"?search_query=cat:{category}"
        f"&sortBy=submittedDate&sortOrder=descending"
        f"&start=0&max_results={limit}"
    )
    feed = feedparser.parse(api, agent=USER_AGENT)
    items: list[dict] = []
    for entry in feed.entries[:limit]:
        title = _strip_html(entry.get("title", "")).strip()
        link = entry.get("link", "")
        # Prefer abstract page (HTML) over PDF
        for ln in entry.get("links", []) or []:
            if ln.get("type") == "text/html" and ln.get("href"):
                link = ln["href"]
                break
        if not title or not link:
            continue
        authors = ", ".join(a.get("name", "") for a in (entry.get("authors") or [])[:5])
        summary = _strip_html(entry.get("summary", ""))
        desc = f"{summary}\n\nAuthors: {authors}" if authors else summary
        items.append(
            {
                "type": "paper",
                "title": title,
                "url": link,
                "source": f"arXiv {category}",
                "description": desc,
                "published_at": _struct_time_to_iso(entry.get("published_parsed"))
                or _parse_dt(entry.get("published", "")),
            }
        )
    return items


# ---------------------------------------------------------------------------
# GitHub (trending by topic via the search API)
# ---------------------------------------------------------------------------

def fetch_github_topic(topic: str, limit: int = 8, days: int = 7) -> list[dict]:
    """Most-starred repos pushed in the last `days` days for a topic."""
    from datetime import timedelta

    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    api = "https://api.github.com/search/repositories"
    params = {
        "q": f"topic:{topic} pushed:>{since}",
        "sort": "stars",
        "order": "desc",
        "per_page": limit,
    }
    headers = {"Accept": "application/vnd.github+json"}
    import os
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        resp = _http_get(api, params=params, headers=headers)
        resp.raise_for_status()
    except Exception as e:
        print(f"[github] topic={topic} failed: {e}")
        return []
    data = resp.json()
    items: list[dict] = []
    for repo in data.get("items", [])[:limit]:
        full_name = repo.get("full_name", "")
        url = repo.get("html_url", "")
        desc = repo.get("description") or ""
        stars = repo.get("stargazers_count", 0)
        lang = repo.get("language") or ""
        meta_bits = [f"⭐ {stars}"]
        if lang:
            meta_bits.append(lang)
        items.append(
            {
                "type": "repo",
                "title": f"{full_name}",
                "url": url,
                "source": f"GitHub · {topic} · {' · '.join(meta_bits)}",
                "description": desc,
                "published_at": _parse_dt(repo.get("pushed_at", "")),
            }
        )
    return items


# ---------------------------------------------------------------------------
# Bilibili (search videos by keyword)
# ---------------------------------------------------------------------------

_BILI_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# Module-level session so the buvid3 cookie (needed to defeat the 412
# precondition gate on the search API) is reused across keywords.
_bili_session: requests.Session | None = None


def _bili_get_session() -> requests.Session:
    global _bili_session
    if _bili_session is not None:
        return _bili_session
    s = requests.Session()
    s.headers.update(_BILI_HEADERS)
    try:
        # Hitting the homepage seeds buvid3 / b_nut cookies.
        s.get("https://www.bilibili.com/", timeout=HTTP_TIMEOUT)
    except Exception as e:
        print(f"[bilibili] warmup failed: {e}")
    # As a safety net, set a deterministic buvid3 in case the homepage
    # didn't return one (some networks strip Set-Cookie).
    if "buvid3" not in s.cookies:
        import uuid
        s.cookies.set("buvid3", str(uuid.uuid4()).upper() + "infoc",
                      domain=".bilibili.com")
    _bili_session = s
    return s


def fetch_bilibili_search(
    keyword: str,
    limit: int = 5,
    min_play: int = 3000,
    order: str = "totalrank",
) -> list[dict]:
    """Bilibili video search.

    order: totalrank | click | pubdate | dm | stow
    min_play: skip low-quality / spam results below this play count
    """
    api = "https://api.bilibili.com/x/web-interface/search/type"
    params = {
        "search_type": "video",
        "keyword": keyword,
        "order": order,
        "page": 1,
    }
    session = _bili_get_session()
    try:
        resp = session.get(api, params=params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[bilibili] keyword={keyword} failed: {e}")
        return []
    if data.get("code") != 0:
        print(f"[bilibili] keyword={keyword} api error: {data.get('message')}")
        return []

    results = data.get("data", {}).get("result", []) or []
    items: list[dict] = []
    for r in results:
        play = int(r.get("play") or 0)
        if play < min_play:
            continue
        title = _strip_html(r.get("title", ""))
        bvid = r.get("bvid", "")
        url = f"https://www.bilibili.com/video/{bvid}" if bvid else r.get("arcurl", "")
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        if not title or not url:
            continue
        ts = r.get("pubdate") or 0
        published = (
            datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else ""
        )
        author = r.get("author") or ""
        duration = r.get("duration") or ""
        meta = [f"▶ {play}"]
        if author:
            meta.append(f"UP·{author}")
        if duration:
            meta.append(duration)
        items.append(
            {
                "type": "video",
                "title": title,
                "url": url,
                "source": f"Bilibili · {keyword} · {' · '.join(meta)}",
                "description": _strip_html(r.get("description") or "") or title,
                "published_at": published,
            }
        )
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------------------
# Hacker News (front-page stories filtered by AI keywords)
# ---------------------------------------------------------------------------

_HN_KEYWORDS = (
    "ai", "llm", "gpt", "agent", "rag", "diffusion", "transformer",
    "openai", "anthropic", "claude", "gemini", "deepseek", "mistral",
    "neural", "machine learning", "ml ", "embedding", "vector",
)


def fetch_hackernews(limit: int = 8) -> list[dict]:
    try:
        ids = _http_get("https://hacker-news.firebaseio.com/v0/topstories.json").json()
    except Exception as e:
        print(f"[hn] topstories failed: {e}")
        return []
    items: list[dict] = []
    for sid in ids[:80]:
        try:
            story = _http_get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json"
            ).json()
        except Exception:
            continue
        if not story or story.get("type") != "story":
            continue
        title = (story.get("title") or "").strip()
        url = story.get("url") or f"https://news.ycombinator.com/item?id={sid}"
        if not title:
            continue
        if not any(k in title.lower() for k in _HN_KEYWORDS):
            continue
        ts = story.get("time")
        published = (
            datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else ""
        )
        items.append(
            {
                "type": "blog",
                "title": title,
                "url": url,
                "source": f"Hacker News · {story.get('score', 0)} pts",
                "description": title,  # HN stories rarely have summaries
                "published_at": published,
            }
        )
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------------------
# SOURCES — edit freely
# ---------------------------------------------------------------------------

# Each entry is (callable, kwargs).
SOURCES: list[tuple[Callable[..., list[dict]], dict]] = [
    # --- Blogs (RSS) ---
    (fetch_rss, {"url": "https://openai.com/blog/rss/",
                 "source_name": "OpenAI Blog", "kind": "blog", "limit": 5}),
    (fetch_rss, {"url": "https://huggingface.co/blog/feed.xml",
                 "source_name": "Hugging Face Blog", "kind": "blog", "limit": 5}),
    (fetch_rss, {"url": "https://blog.research.google/feeds/posts/default",
                 "source_name": "Google Research Blog", "kind": "blog", "limit": 5}),
    (fetch_rss, {"url": "https://bair.berkeley.edu/blog/feed.xml",
                 "source_name": "BAIR (Berkeley AI)", "kind": "blog", "limit": 4}),
    (fetch_rss, {"url": "https://www.deepmind.com/blog/rss.xml",
                 "source_name": "Google DeepMind", "kind": "blog", "limit": 4}),

    # --- Papers (arXiv) ---
    (fetch_arxiv, {"category": "cs.AI", "limit": 6}),
    (fetch_arxiv, {"category": "cs.LG", "limit": 6}),
    (fetch_arxiv, {"category": "cs.CL", "limit": 6}),

    # --- GitHub trending by topic ---
    (fetch_github_topic, {"topic": "llm", "limit": 6}),
    (fetch_github_topic, {"topic": "agent", "limit": 5}),
    (fetch_github_topic, {"topic": "rag", "limit": 4}),
    (fetch_github_topic, {"topic": "diffusion-models", "limit": 4}),

    # --- YouTube channels (RSS) ---
    # Channel id from page source: ytInitialData -> "channelId"
    (fetch_rss, {  # Two Minute Papers
        "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCbfYPyITQ-7l4upoX8nvctg",
        "source_name": "Two Minute Papers", "kind": "video", "limit": 4}),
    (fetch_rss, {  # Yannic Kilcher
        "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCZHmQk67mSJgfCCTn7xBfew",
        "source_name": "Yannic Kilcher", "kind": "video", "limit": 4}),
    (fetch_rss, {  # AI Explained
        "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCNJ1Ymd5yFuUPtn21xtRbbw",
        "source_name": "AI Explained", "kind": "video", "limit": 4}),

    # --- Bilibili 视频 (按关键词搜索, 按相关度排序, 过滤低播放量) ---
    (fetch_bilibili_search, {"keyword": "大模型", "limit": 4, "min_play": 5000}),
    (fetch_bilibili_search, {"keyword": "AI Agent", "limit": 4, "min_play": 3000}),
    (fetch_bilibili_search, {"keyword": "AIGC", "limit": 3, "min_play": 5000}),
    (fetch_bilibili_search, {"keyword": "强化学习", "limit": 3, "min_play": 3000}),

    # --- Misc aggregator ---
    (fetch_hackernews, {"limit": 6}),
]


def collect_all() -> list[dict]:
    """Run every source, swallow individual failures, return merged items."""
    all_items: list[dict] = []
    for fn, kwargs in SOURCES:
        label = f"{fn.__name__}({kwargs})"
        try:
            items = fn(**kwargs) or []
            print(f"[ok] {label}: {len(items)} items")
            all_items.extend(items)
        except Exception as e:
            print(f"[err] {label}: {e}")
    return all_items
