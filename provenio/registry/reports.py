"""报告与批注的档案库读写（PW-W4）。"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "dataset_id": row["dataset_id"],
        "run_ids": json.loads(row["run_ids_json"] or "[]"),
        "share": json.loads(row["share_json"] or "{}"),
        "content_md": row["content_md"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_report(
    conn: sqlite3.Connection,
    *,
    title: str,
    dataset_id: int | None,
    run_ids: list[int],
    share: dict[str, Any],
    content_md: str,
) -> dict[str, Any]:
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO reports (title, dataset_id, run_ids_json, share_json, content_md,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            title,
            dataset_id,
            json.dumps(run_ids),
            json.dumps(share, ensure_ascii=False),
            content_md,
            now,
            now,
        ),
    )
    conn.commit()
    return get_report(conn, int(cur.lastrowid))  # type: ignore[arg-type]


def get_report(conn: sqlite3.Connection, report_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM reports WHERE id = ?", (int(report_id),)).fetchone()
    return _row(row) if row is not None else None


def list_reports(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM reports ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [_row(row) for row in rows]


def update_report(
    conn: sqlite3.Connection, report_id: int, fields: dict[str, Any]
) -> dict[str, Any] | None:
    sets: list[str] = []
    args: list[Any] = []
    mapping = {
        "title": "title",
        "dataset_id": "dataset_id",
        "content_md": "content_md",
    }
    for key, column in mapping.items():
        if key in fields:
            sets.append(f"{column} = ?")
            args.append(fields[key])
    if "run_ids" in fields:
        sets.append("run_ids_json = ?")
        args.append(json.dumps(fields["run_ids"]))
    if "share" in fields:
        sets.append("share_json = ?")
        args.append(json.dumps(fields["share"], ensure_ascii=False))
    if not sets:
        return get_report(conn, report_id)
    sets.append("updated_at = ?")
    args.append(now_iso())
    args.append(int(report_id))
    conn.execute(f"UPDATE reports SET {', '.join(sets)} WHERE id = ?", args)
    conn.commit()
    return get_report(conn, report_id)


def delete_report(conn: sqlite3.Connection, report_id: int) -> bool:
    cur = conn.execute("DELETE FROM reports WHERE id = ?", (int(report_id),))
    conn.commit()
    return cur.rowcount > 0


def add_annotation(
    conn: sqlite3.Connection,
    report_id: int,
    *,
    anchor: str,
    text: str,
    author: str = "",
) -> dict[str, Any]:
    cur = conn.execute(
        "INSERT INTO report_annotations (report_id, anchor, text, author, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (int(report_id), anchor, text, author, now_iso()),
    )
    conn.commit()
    return {
        "id": int(cur.lastrowid),  # type: ignore[arg-type]
        "report_id": int(report_id),
        "anchor": anchor,
        "text": text,
        "author": author,
    }


def list_annotations(conn: sqlite3.Connection, report_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, report_id, anchor, text, author, created_at FROM report_annotations"
        " WHERE report_id = ? ORDER BY id",
        (int(report_id),),
    ).fetchall()
    return [dict(row) for row in rows]
