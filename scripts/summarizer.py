"""Optional LLM summarizer.

If OPENAI_API_KEY (or compatible) is set in the environment, each item is
summarized into Chinese with a fixed schema:

    - 它解决什么问题
    - 怎么用 / 关键技术
    - （论文/项目还会带上一句价值/亮点）

When no key is configured, falls back to a clean truncation of the original
description so the page is still useful.

Compatible with any OpenAI-compatible endpoint:
    OPENAI_API_KEY    required when summarization is enabled
    OPENAI_BASE_URL   default https://api.openai.com/v1
    OPENAI_MODEL      default gpt-4o-mini
"""
from __future__ import annotations

import json
import os
import textwrap
import time

import requests

PROMPT = """你是 AI 技术情报编辑。读完下面这条 {kind} 信息后，用中文写一段 80~140 字的总结，必须明确写出三点，按这个格式：
- 解决什么问题：...
- 怎么用 / 关键技术：...
- 价值或亮点：...

只输出这三行，不要写额外标题或解释。

标题：{title}
来源：{source}
原文：{description}
"""

FALLBACK_LIMIT = 360  # chars used when LLM is unavailable

# 来源类型中文映射
_TYPE_CN = {"blog": "博客", "paper": "论文", "repo": "开源项目", "video": "视频"}


def _have_llm() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def _truncate(text: str, n: int = FALLBACK_LIMIT) -> str:
    text = (text or "").strip()
    if len(text) <= n:
        return text
    return text[:n].rstrip() + "…"


def _fallback_cn(item: dict) -> str:
    """无 LLM 时生成简单中文摘要模板。"""
    kind = _TYPE_CN.get(item.get("type", ""), "资讯")
    title = (item.get("title") or "").strip()
    desc = (item.get("description") or "").strip()
    source = (item.get("source") or "").strip()

    # 如果描述本身就很短或为空，用标题代替
    content = desc if desc and desc != title else title
    content = _truncate(content, 300)

    lines = [f"【{kind}】{title}"]
    if content and content != title:
        lines.append(f"简介：{content}")
    if source:
        lines.append(f"来源：{source}")
    return "\n".join(lines)


def _llm_summarize(item: dict) -> str:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip()
    key = os.environ["OPENAI_API_KEY"].strip()

    prompt = PROMPT.format(
        kind=item.get("type", ""),
        title=item.get("title", ""),
        source=item.get("source", ""),
        description=_truncate(item.get("description", ""), 1800),
    )

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a concise Chinese technical editor."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.3,
        "max_tokens": 400,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    resp = requests.post(
        f"{base}/chat/completions",
        headers=headers,
        data=json.dumps(payload),
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def summarize(item: dict) -> str:
    """Return a summary string for this item; never raises."""
    if not _have_llm():
        return _fallback_cn(item) or "（暂无摘要）"
    try:
        out = _llm_summarize(item)
        return out or _fallback_cn(item) or "（暂无摘要）"
    except Exception as e:
        print(f"[summarizer] fallback (LLM failed: {e})")
        return _fallback_cn(item) or "（暂无摘要）"


def summarize_all(items: list[dict], sleep: float = 0.4) -> None:
    """Add a 'summary' field to each item in place."""
    use_llm = _have_llm()
    print(f"[summarizer] mode={'LLM' if use_llm else 'fallback'} "
          f"items={len(items)}")
    for i, it in enumerate(items, 1):
        it["summary"] = summarize(it)
        if use_llm and i < len(items):
            time.sleep(sleep)  # be gentle with rate limits
