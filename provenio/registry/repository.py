"""卡片写入与检索索引维护的公共仓储函数。"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def make_bigrams(text: str) -> str:
    """把文本转为相邻两字/字符拼接的二元切分（空格分隔）。"""
    chars = [c for c in text if not c.isspace()]
    if len(chars) < 2:
        return " ".join(chars)
    return " ".join(chars[i] + chars[i + 1] for i in range(len(chars) - 1))


def reindex_card(
    conn: sqlite3.Connection, card_id: int, title: str, summary: str, body: str
) -> None:
    """重建一条卡片在两套 FTS5 表中的索引（rowid = cards.id）。"""
    conn.execute("DELETE FROM docs_fts WHERE rowid=?", (card_id,))
    conn.execute("DELETE FROM docs_bigram WHERE rowid=?", (card_id,))
    conn.execute(
        "INSERT INTO docs_fts(rowid, title, summary, body_trigram) VALUES (?, ?, ?, ?)",
        (card_id, title, summary, body),
    )
    conn.execute(
        "INSERT INTO docs_bigram(rowid, title, summary, body_bigram) VALUES (?, ?, ?, ?)",
        (
            card_id,
            make_bigrams(title),
            make_bigrams(summary),
            make_bigrams(body),
        ),
    )


def find_card_by_source_ref(
    conn: sqlite3.Connection, project_id: int, source_ref: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM cards WHERE project_id=? AND source_ref=? ORDER BY id LIMIT 1",
        (project_id, source_ref),
    ).fetchone()


def upsert_card(
    conn: sqlite3.Connection,
    project_id: int,
    *,
    kind: str,
    title: str,
    summary: str = "",
    body: str = "",
    question: str = "",
    status: str = "draft",
    thesis_ref: str | None = None,
    created_by: str = "human",
    source_ref: str | None = None,
    source_path: str | None = None,
    confirmed_by_user: int = 0,
    extra: dict[str, Any] | None = None,
    number_sources: Any = None,
) -> int:
    """按 (project_id, source_ref) 幂等写入卡片；无 source_ref 时总是新建。

    更新已有卡片时保留 created_at、status、confirmed_by_user 与 created_by。
    """
    extra_json = json.dumps(extra or {}, ensure_ascii=False, sort_keys=True)
    now = now_iso()
    existing = (
        find_card_by_source_ref(conn, project_id, source_ref) if source_ref else None
    )
    if existing is not None:
        card_id = int(existing["id"])
        conn.execute(
            "UPDATE cards SET kind=?, title=?, summary=?, body=?, question=?, "
            "thesis_ref=COALESCE(?, thesis_ref), source_path=?, updated_at=?, extra_json=? "
            "WHERE id=?",
            (
                kind,
                title,
                summary,
                body,
                question,
                thesis_ref,
                source_path,
                now,
                extra_json,
                card_id,
            ),
        )
    else:
        cur = conn.execute(
            "INSERT INTO cards(project_id, kind, title, summary, body, question, status, "
            "thesis_ref, created_by, source_ref, source_path, created_at, updated_at, "
            "confirmed_by_user, extra_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                project_id,
                kind,
                title,
                summary,
                body,
                question,
                status,
                thesis_ref,
                created_by,
                source_ref,
                source_path,
                now,
                now,
                confirmed_by_user,
                extra_json,
            ),
        )
        card_id = int(cur.lastrowid)
    reindex_card(conn, card_id, title, summary, body)
    from provenio.registry.bindings import sync_card_numbers

    sync_card_numbers(conn, card_id, summary, number_sources)
    conn.commit()
    return card_id


def card_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    try:
        data["extra"] = json.loads(data.get("extra_json") or "{}")
    except json.JSONDecodeError:
        data["extra"] = {}
    return data
