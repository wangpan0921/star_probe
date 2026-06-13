#!/usr/bin/env python3
"""Star Probe — main entry point.

Usage:
    python3 fetch_feed.py            # fetch all sources, write data/feed.json
    python3 fetch_feed.py --no-llm   # disable LLM summarizer for this run
    python3 fetch_feed.py --limit 80 # cap output size

Designed to be safe to re-run: idempotent, deterministic ordering, never
deletes anything except by overwriting feed.json.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Make sibling files importable when run from any cwd.
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv(SCRIPT_DIR.parent / ".env")
except Exception:
    pass

import sources  # noqa: E402
import summarizer  # noqa: E402

ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "data"
FEED_PATH = DATA_DIR / "feed.json"
HISTORY_PATH = DATA_DIR / "history.json"


def _normalize_url(u: str) -> str:
    return (u or "").strip().rstrip("/").lower()


def deduplicate(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for it in items:
        key = _normalize_url(it.get("url", ""))
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def sort_items(items: list[dict]) -> list[dict]:
    type_rank = {"paper": 0, "blog": 1, "repo": 2, "video": 3}
    def k(it: dict):
        return (
            type_rank.get(it.get("type", ""), 9),
            -1 * _ts(it.get("published_at", "")),
        )
    return sorted(items, key=k)


def _ts(iso: str) -> float:
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def write_history(items: list[dict]) -> None:
    """Keep a rolling list of URLs we've seen so we can audit later."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).date().isoformat()
    history = {}
    if HISTORY_PATH.exists():
        try:
            history = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            history = {}
    history[today] = sorted({it.get("url", "") for it in items if it.get("url")})
    # Keep only last 30 days
    keys = sorted(history.keys())
    for old in keys[:-30]:
        history.pop(old, None)
    HISTORY_PATH.write_text(
        json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true", help="disable LLM summarizer")
    ap.add_argument("--limit", type=int, default=120,
                    help="max items in feed.json (default 120)")
    args = ap.parse_args()

    if args.no_llm:
        os.environ.pop("OPENAI_API_KEY", None)

    print(f"[fetch] start at {datetime.now(timezone.utc).isoformat()}")
    raw = sources.collect_all()
    print(f"[fetch] collected {len(raw)} raw items")

    items = deduplicate(raw)
    items = sort_items(items)
    items = items[: args.limit]
    print(f"[fetch] kept {len(items)} after dedup/sort/limit")

    summarizer.summarize_all(items)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "items": items,
    }
    FEED_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_history(items)
    print(f"[fetch] wrote {FEED_PATH} ({len(items)} items)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
