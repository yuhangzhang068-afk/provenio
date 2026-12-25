"""任务相关的记录查询：孤儿、过期候选、认领关系、数字、版本族、溯源图。"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from typing import Any

MAX_ROWS = 500


def _prefix_range(directory: str) -> tuple[str, str]:
    """目录前缀转索引可用范围（等价 LIKE 'dir/%'，但能命中索引）。"""
    prefix = directory.rstrip("/") + "/"
    return prefix, prefix[:-1] + "0"


def _iso_to_epoch(value: str | None) -> float:
    """把 ISO 时间转成 Unix 秒；无法解析时返回 0（视为最旧）。"""
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def source_paths(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT source_path FROM cards WHERE source_path IS NOT NULL AND source_path<>''"
    ).fetchall()
    return [row["source_path"] for row in rows]


def claimed_unions(conn: sqlite3.Connection) -> list[tuple[str, list[Any]]]:
    """构造"已认领"的 UNION 分支：精确路径一条、每个目录一条（都走索引）。"""
    paths = source_paths(conn)
    if not paths:
        return []
    branches: list[tuple[str, list[Any]]] = []
    placeholders = ",".join("?" * len(paths))
    branches.append(
        (f"SELECT rel_path FROM assets WHERE rel_path IN ({placeholders})", list(paths))
    )
    for directory in sorted({os.path.dirname(p) for p in paths if os.path.dirname(p)}):
        low, high = _prefix_range(directory)
        branches.append(
            ("SELECT rel_path FROM assets WHERE rel_path>=? AND rel_path<?", [low, high])
        )
    return branches


def orphan_assets(
    conn: sqlite3.Connection, *, limit: int = 50, kind: str | None = None
) -> dict[str, Any]:
    """未被任何卡片认领的资产（目录口径），并给出分类型统计。"""
    branches = claimed_unions(conn)
    if not branches:
        return {"total": 0, "by_kind": [], "items": [], "basis": "库里没有卡片来源路径"}
    claimed_sql = " UNION ".join(sql for sql, _ in branches)
    claimed_params = [param for _, params in branches for param in params]
    kind_sql = " AND a.kind=?" if kind else ""
    kind_params: list[Any] = [kind] if kind else []
    by_kind = _rows(
        conn,
        f"SELECT a.kind AS kind, COUNT(*) AS n FROM assets a "
        f"WHERE a.exists_flag=1 AND a.rel_path NOT IN ({claimed_sql}) "
        f"GROUP BY a.kind",
        tuple(claimed_params),
    )
    total = conn.execute(
        f"SELECT COUNT(*) FROM assets a WHERE a.exists_flag=1 "
        f"AND a.rel_path NOT IN ({claimed_sql}){kind_sql}",
        (*claimed_params, *kind_params),
    ).fetchone()[0]
    items = _rows(
        conn,
        f"SELECT a.id AS asset_id, a.rel_path, a.kind, a.size, a.mtime, a.sha256 "
        f"FROM assets a WHERE a.exists_flag=1 AND a.rel_path NOT IN ({claimed_sql})"
        f"{kind_sql} ORDER BY a.mtime DESC LIMIT ?",
        (*claimed_params, *kind_params, min(limit, MAX_ROWS)),
    )
    return {
        "total": int(total),
        "by_kind": by_kind,
        "items": items,
        "basis": "认领口径：卡片 source_path 的精确匹配或同目录归属；card_assets 关联表当前为空",
    }


def stale_candidates(conn: sqlite3.Connection, *, limit: int = 50) -> dict[str, Any]:
    """过期候选：同目录下有脚本比卡片更新时间晚，卡片的数字可能已过期。

    这是**候选**而非结论：依据是同目录脚本的 mtime 晚于卡片 updated_at。
    """
    items: list[dict] = []
    cards = _rows(
        conn,
        "SELECT id AS card_id, title, source_path, updated_at FROM cards "
        "WHERE source_path IS NOT NULL AND source_path<>'' ORDER BY id",
    )
    for card in cards:
        directory = os.path.dirname(card["source_path"])
        if not directory:
            continue
        updated_ts = _iso_to_epoch(card["updated_at"])
        low, high = _prefix_range(directory)
        newer = _rows(
            conn,
            "SELECT rel_path, kind, mtime FROM assets WHERE rel_path>=? AND rel_path<? "
            "AND kind IN ('script','table') AND exists_flag=1 AND mtime > ? "
            "ORDER BY mtime DESC LIMIT 3",
            (low, high, updated_ts),
        )
        if not newer:
            continue
        items.append(
            {
                "card_id": card["card_id"],
                "title": card["title"],
                "source_path": card["source_path"],
                "updated_at": card["updated_at"],
                "newer_inputs": newer,
                "reason": "同目录脚本或结果表的修改时间晚于卡片更新时间",
            }
        )
        if len(items) >= min(limit, MAX_ROWS):
            break
    return {
        "total": len(items),
        "items": items,
        "basis": "候选判定：同目录 kind in (script, table) 的资产 mtime 晚于卡片 updated_at",
    }


def card_numbers(conn: sqlite3.Connection, *, limit: int = 100, verified: int | None = None):
    where = ""
    params: list[Any] = []
    if verified is not None:
        where = " WHERE n.verified=?"
        params.append(verified)
    rows = _rows(
        conn,
        f"SELECT n.id AS number_id, n.card_id, c.title AS card_title, n.value_text, "
        f"n.start_pos, n.end_pos, n.source_pointer, n.verified FROM card_numbers n "
        f"JOIN cards c ON c.id=n.card_id{where} ORDER BY n.card_id, n.start_pos LIMIT ?",
        (*params, min(limit, MAX_ROWS)),
    )
    for row in rows:
        pointer = row["source_pointer"]
        if isinstance(pointer, str) and pointer:
            try:
                row["source_pointer"] = json.loads(pointer)
            except json.JSONDecodeError:
                pass
        elif not pointer:
            row["source_pointer"] = None
    return rows


def bind_number(
    conn: sqlite3.Connection,
    *,
    number_id: int,
    pointer: dict[str, Any],
    verified: bool = True,
) -> bool:
    """把一个数字绑定到来源指针（人工确认后调用）。"""
    cur = conn.execute(
        "UPDATE card_numbers SET source_pointer=?, verified=? WHERE id=?",
        (json.dumps(pointer, ensure_ascii=False), 1 if verified else 0, number_id),
    )
    conn.commit()
    return cur.rowcount > 0


def families(conn: sqlite3.Connection, *, state: str | None = "proposed") -> list[dict]:
    where = ""
    params: list[Any] = []
    if state:
        where = " WHERE state=?"
        params.append(state)
    items = _rows(
        conn,
        f"SELECT id, name, rule, members_json, successor, state, created_at "
        f"FROM family_proposals{where} ORDER BY id",
        tuple(params),
    )
    for item in items:
        try:
            item["members"] = json.loads(item.pop("members_json") or "[]")
        except json.JSONDecodeError:
            item["members"] = []
    return items


def provenance_graph(conn: sqlite3.Connection, card_id: int) -> dict[str, Any] | None:
    """卡片 → 来源文件 → 同目录脚本/结果表的溯源图数据（节点 + 边）。"""
    card = conn.execute(
        "SELECT id, title, source_path, status, updated_at FROM cards WHERE id=?", (card_id,)
    ).fetchone()
    if card is None:
        return None
    nodes: list[dict] = []
    edges: list[dict] = []
    card_node = {
        "id": f"card-{card_id}",
        "type": "card",
        "label": card["title"],
        "status": card["status"],
    }
    nodes.append(card_node)
    source_path = card["source_path"]
    if source_path:
        asset = conn.execute(
            "SELECT id, rel_path, kind, mtime, sha256 FROM assets WHERE rel_path=?",
            (source_path,),
        ).fetchone()
        asset_id = f"asset-{asset['id']}" if asset else "asset-missing"
        nodes.append(
            {
                "id": asset_id,
                "type": "asset",
                "label": source_path.rsplit("/", 1)[-1],
                "kind": asset["kind"] if asset else "missing",
                "rel_path": source_path,
                "sha256": asset["sha256"] if asset else None,
                "missing": asset is None,
            }
        )
        edges.append({"source": card_node["id"], "target": asset_id, "label": "来自"})
        directory = os.path.dirname(source_path)
        if directory:
            low, high = _prefix_range(directory)
            for row in conn.execute(
                "SELECT id, rel_path, kind, mtime FROM assets WHERE rel_path>=? AND rel_path<? "
                "AND kind IN ('script','table') AND exists_flag=1 ORDER BY mtime DESC LIMIT 6",
                (low, high),
            ):
                node_id = f"asset-{row['id']}"
                nodes.append(
                    {
                        "id": node_id,
                        "type": "asset",
                        "label": row["rel_path"].rsplit("/", 1)[-1],
                        "kind": row["kind"],
                        "rel_path": row["rel_path"],
                        "mtime": row["mtime"],
                    }
                )
                edges.append({"source": node_id, "target": card_node["id"], "label": "可能产出"})
    return {"nodes": nodes, "edges": edges}


def card_detail(conn: sqlite3.Connection, card_id: int) -> dict[str, Any] | None:
    """卡片详情：状态、来源、数字及其核验状态（数字带真实 id，便于人工确认绑定）。"""
    row = conn.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
    if row is None:
        return None
    numbers = []
    for num in conn.execute(
        "SELECT id, value_text, start_pos, end_pos, source_pointer, verified "
        "FROM card_numbers WHERE card_id=? ORDER BY start_pos, id",
        (card_id,),
    ).fetchall():
        pointer = num["source_pointer"]
        if isinstance(pointer, str) and pointer:
            try:
                pointer = json.loads(pointer)
            except json.JSONDecodeError:
                pass
        elif not pointer:
            pointer = None
        numbers.append(
            {
                "number_id": int(num["id"]),
                "card_id": card_id,
                "card_title": row["title"],
                "value_text": num["value_text"],
                "start_pos": int(num["start_pos"]),
                "end_pos": int(num["end_pos"]),
                "source_pointer": pointer,
                "verified": int(num["verified"]),
            }
        )
    return {
        "card_id": card_id,
        "title": row["title"],
        "kind": row["kind"],
        "status": row["status"],
        "summary": row["summary"] or "",
        "body": row["body"] or "",
        "source_path": row["source_path"],
        "updated_at": row["updated_at"],
        "confirmed_by_user": int(row["confirmed_by_user"] or 0),
        "numbers": numbers,
    }


def delivery_manifest(conn: sqlite3.Connection, *, limit: int = 100) -> dict[str, Any]:
    """交付包清单预览：认领范围内的资产及其哈希状态（真实数据）。"""
    branches = claimed_unions(conn)
    if not branches:
        return {
            "total": 0,
            "with_sha256": 0,
            "without_sha256": 0,
            "items": [],
            "basis": "库里没有卡片来源路径",
        }
    claimed_sql = " UNION ".join(sql for sql, _ in branches)
    claimed_params = [param for _, params in branches for param in params]
    total = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT rel_path FROM assets WHERE exists_flag=1 "
        f"AND rel_path IN ({claimed_sql}))",
        tuple(claimed_params),
    ).fetchone()[0]
    with_hash = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT rel_path FROM assets WHERE exists_flag=1 "
        f"AND sha256 IS NOT NULL AND sha256<>'' AND rel_path IN ({claimed_sql}))",
        tuple(claimed_params),
    ).fetchone()[0]
    items = _rows(
        conn,
        f"SELECT a.id AS asset_id, a.rel_path, a.kind, a.size, a.mtime, a.sha256, a.fingerprint "
        f"FROM assets a WHERE a.exists_flag=1 AND a.rel_path IN ({claimed_sql}) "
        f"ORDER BY a.rel_path LIMIT ?",
        (*claimed_params, min(limit, MAX_ROWS)),
    )
    return {
        "total": int(total),
        "with_sha256": int(with_hash),
        "without_sha256": int(total) - int(with_hash),
        "items": items,
        "basis": "认领口径同 /api/orphans；清单为预览，导出 RO-Crate 在波次 E 实现",
    }


def consistency_summary(conn: sqlite3.Connection, *, limit: int = 50) -> dict[str, Any]:
    """一致性监视：稿件数字与结果表的比对现状（真实计数）。"""
    claims = conn.execute("SELECT COUNT(*) FROM claim").fetchone()[0]
    support = conn.execute("SELECT COUNT(*) FROM claim_support").fetchone()[0]
    total_numbers = conn.execute("SELECT COUNT(*) FROM card_numbers").fetchone()[0]
    verified = conn.execute(
        "SELECT COUNT(*) FROM card_numbers WHERE verified=1"
    ).fetchone()[0]
    distinct = conn.execute(
        "SELECT COUNT(*) FROM (SELECT value_text FROM card_numbers GROUP BY value_text)"
    ).fetchone()[0]
    repeated = _rows(
        conn,
        "SELECT value_text, COUNT(*) AS n FROM card_numbers GROUP BY value_text "
        "HAVING n > 1 ORDER BY n DESC LIMIT ?",
        (min(limit, MAX_ROWS),),
    )
    return {
        "claims": int(claims),
        "claim_support": int(support),
        "numbers_total": int(total_numbers),
        "numbers_verified": int(verified),
        "distinct_values": int(distinct),
        "repeated_values": repeated,
        "mismatches": [],
        "basis": "稿件绑定记录来自 claim / claim_support；当前库中尚无可比对对象，如实为 0",
    }
