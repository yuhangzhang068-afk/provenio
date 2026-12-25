"""档案库常用查询：状态汇总、卡片详情、溯源与最近变动。"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from provenio.registry.repository import card_to_dict
from provenio.registry.volumes import list_volumes


def status_of(conn: sqlite3.Connection, project_id: int | None = None) -> dict:
    where = " WHERE project_id=?" if project_id is not None else ""
    params: tuple = (project_id,) if project_id is not None else ()

    cards_total = conn.execute(
        f"SELECT COUNT(*) FROM cards{where}", params
    ).fetchone()[0]
    by_status = {
        row["status"]: row["n"]
        for row in conn.execute(
            f"SELECT status, COUNT(*) AS n FROM cards{where} GROUP BY status", params
        )
    }
    assets_where = " WHERE project_id=?" if project_id is not None else ""
    assets_total = conn.execute(
        f"SELECT COUNT(*) FROM assets{assets_where}", params
    ).fetchone()[0]
    assets_existing = conn.execute(
        f"SELECT COUNT(*) FROM assets{assets_where}"
        + (" AND exists_flag=1" if assets_where else " WHERE exists_flag=1"),
        params,
    ).fetchone()[0]
    asset_sql = (
        "SELECT COUNT(*) FROM assets a WHERE a.exists_flag=1"
        + (" AND a.project_id=?" if project_id is not None else "")
        + " AND NOT EXISTS (SELECT 1 FROM card_assets ca WHERE ca.asset_id=a.id)"
    )
    orphan_assets = conn.execute(asset_sql, params).fetchone()[0]
    numbers_where = (
        " WHERE verified=0 AND card_id IN (SELECT id FROM cards WHERE project_id=?)"
        if project_id is not None
        else " WHERE verified=0"
    )
    unverified_numbers = conn.execute(
        f"SELECT COUNT(*) FROM card_numbers{numbers_where}", params
    ).fetchone()[0]
    proposals_where = (
        " WHERE state='proposed'"
        if project_id is None
        else " WHERE state='proposed'"
    )
    family_proposals = conn.execute(
        f"SELECT COUNT(*) FROM family_proposals{proposals_where}"
    ).fetchone()[0]
    volumes = list_volumes(conn, project_id)
    return {
        "cards_total": cards_total,
        "by_status": by_status,
        "drafts": by_status.get("draft", 0),
        "finals": by_status.get("final", 0),
        "unclaimed": by_status.get("unclaimed", 0),
        "assets_total": assets_total,
        "assets_existing": assets_existing,
        "orphan_assets": orphan_assets,
        "unverified_numbers": unverified_numbers,
        "family_proposals": family_proposals,
        "volumes": volumes,
        "offline_volumes": sum(1 for v in volumes if not v["online"]),
    }


def get_card(conn: sqlite3.Connection, card_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
    if row is None:
        return None
    card = card_to_dict(row)
    numbers = [
        dict(r)
        for r in conn.execute(
            "SELECT value_text, start_pos, end_pos, source_pointer, verified "
            "FROM card_numbers WHERE card_id=? ORDER BY start_pos, id",
            (card_id,),
        ).fetchall()
    ]
    for num in numbers:
        if num["source_pointer"]:
            try:
                num["source_pointer"] = json.loads(num["source_pointer"])
            except json.JSONDecodeError:
                pass
    card["numbers"] = numbers
    return card


def list_recent(
    conn: sqlite3.Connection,
    *,
    project_id: int | None = None,
    days: int = 7,
    limit: int = 20,
) -> list[dict]:
    """最近变动的卡片（按 updated_at 降序，限定最近 days 天；无则返回空）。"""
    cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    sql = "SELECT * FROM cards WHERE updated_at >= ?"
    params: list = [cutoff]
    if project_id is not None:
        sql += " AND project_id=?"
        params.append(project_id)
    sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    params.append(limit)
    return [card_to_dict(r) for r in conn.execute(sql, params).fetchall()]


def provenance(conn: sqlite3.Connection, card_id: int) -> dict | None:
    card = get_card(conn, card_id)
    if card is None:
        return None
    links = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM links WHERE (src_type='card' AND src_id=?) "
            "OR (dst_type='card' AND dst_id=?) ORDER BY id",
            (str(card_id), str(card_id)),
        ).fetchall()
    ]
    assets = [
        dict(r)
        for r in conn.execute(
            "SELECT a.*, ca.role FROM card_assets ca JOIN assets a ON a.id=ca.asset_id "
            "WHERE ca.card_id=? ORDER BY a.id",
            (card_id,),
        ).fetchall()
    ]
    ledger_refs = [
        dict(r)
        for r in conn.execute(
            "SELECT ledger_file, event_hash FROM ledger_refs WHERE card_id=? ORDER BY event_hash",
            (card_id,),
        ).fetchall()
    ]
    numbers = [
        dict(r)
        for r in conn.execute(
            "SELECT value_text, start_pos, end_pos, source_pointer, verified "
            "FROM card_numbers WHERE card_id=? ORDER BY start_pos, id",
            (card_id,),
        ).fetchall()
    ]
    for num in numbers:
        if num["source_pointer"]:
            try:
                num["source_pointer"] = json.loads(num["source_pointer"])
            except json.JSONDecodeError:
                pass
    return {
        "card": card,
        "links": links,
        "assets": assets,
        "ledger_refs": ledger_refs,
        "numbers": numbers,
    }


def add_link(
    conn: sqlite3.Connection,
    src_type: str,
    src_id: str | int,
    dst_type: str,
    dst_id: str | int,
    rel: str,
) -> int:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO links(src_type, src_id, dst_type, dst_id, rel, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (src_type, str(src_id), dst_type, str(dst_id), rel, now),
    )
    conn.commit()
    return int(cur.lastrowid)
