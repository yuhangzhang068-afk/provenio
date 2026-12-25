"""来源绑定：提取卡片摘要中的数字，绑定来源指针或标记为未核验。"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any

NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])\d+(?:\.\d+)?(?:[eE][+-]?\d+)?%?")
PATH_KEYS = ("path", "file", "source_path")
LOCATOR_KEYS = ("locator", "line", "cell", "row", "column", "page", "section", "sheet")
TABLE_KEYS = ("table", "table_no")
LEDGER_KEYS = ("event_hash", "ledger_file")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def extract_numbers(text: str) -> list[dict]:
    """返回摘要中每个数字的 (value, start, end)。"""
    if not text:
        return []
    return [
        {"value": m.group(0), "start": m.start(), "end": m.end()}
        for m in NUMBER_RE.finditer(text)
    ]


def _normalize_sources(sources: Any) -> dict[str, dict]:
    if not sources:
        return {}
    if isinstance(sources, dict):
        return {str(k): v for k, v in sources.items() if isinstance(v, dict)}
    if isinstance(sources, list):
        result: dict[str, dict] = {}
        for item in sources:
            if isinstance(item, dict) and item.get("value") is not None:
                result[str(item["value"])] = item
        return result
    return {}


def is_valid_pointer(ptr: Any) -> bool:
    """有效指针：路径+位置，或表号，或账本事件。"""
    if not isinstance(ptr, dict):
        return False
    has_path = any(ptr.get(k) for k in PATH_KEYS)
    has_locator = any(ptr.get(k) for k in LOCATOR_KEYS)
    has_table = any(ptr.get(k) for k in TABLE_KEYS)
    has_ledger = any(ptr.get(k) for k in LEDGER_KEYS)
    if has_path and has_locator:
        return True
    return bool(has_table or has_ledger)


def pointer_location(ptr: Any) -> str:
    if not isinstance(ptr, dict):
        return "未核验"
    path = next((ptr[k] for k in PATH_KEYS if ptr.get(k)), None)
    if path:
        loc = next((ptr[k] for k in LOCATOR_KEYS if ptr.get(k) is not None), "")
        return f"{path}#{loc}" if loc != "" else str(path)
    table = next((ptr[k] for k in TABLE_KEYS if ptr.get(k)), None)
    if table:
        return f"table:{table}"
    event = ptr.get("event_hash")
    if event:
        return f"ledger:{ptr.get('ledger_file', '')}:{event}"
    return "未核验"


def sync_card_numbers(
    conn: sqlite3.Connection,
    card_id: int,
    summary: str,
    sources: Any = None,
) -> list[dict]:
    """重建卡片的数字记录：有有效来源指针标 verified=1，否则 verified=0。"""
    conn.execute("DELETE FROM card_numbers WHERE card_id=?", (card_id,))
    source_map = _normalize_sources(sources)
    now = _now()
    results: list[dict] = []
    for item in extract_numbers(summary):
        ptr = source_map.get(item["value"])
        verified = 1 if is_valid_pointer(ptr) else 0
        ptr_json = json.dumps(ptr, ensure_ascii=False, sort_keys=True) if ptr else None
        cur = conn.execute(
            "INSERT INTO card_numbers(card_id, value_text, start_pos, end_pos, "
            "source_pointer, verified, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                card_id,
                item["value"],
                item["start"],
                item["end"],
                ptr_json,
                verified,
                now,
            ),
        )
        results.append(
            {
                "id": int(cur.lastrowid),
                "value": item["value"],
                "start": item["start"],
                "end": item["end"],
                "source_pointer": ptr if ptr else None,
                "verified": bool(verified),
                "location": pointer_location(ptr) if verified else "未核验",
            }
        )
    return results
