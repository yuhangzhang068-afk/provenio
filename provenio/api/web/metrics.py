"""5 个核心任务的真实指标（波次 B · B3）。

原则：界面上的每个数字都能在这里找到对应的 SQL 与口径说明；
没有真实来源的指标一律不提供，界面也不得凭空造数。
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any


def _one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def _prefix_range(directory: str) -> tuple[str, str]:
    """把目录前缀转成可走索引的范围（等价于 LIKE 'dir/%'，但能命中索引）。"""
    prefix = directory.rstrip("/") + "/"
    return prefix, prefix[:-1] + "0"


def _claimed_assets(conn: sqlite3.Connection) -> tuple[int, int, int]:
    """返回 (精确认领数, 目录口径认领数, 参与计算的不同 source_path 数)。"""
    rows = conn.execute(
        "SELECT DISTINCT source_path FROM cards WHERE source_path IS NOT NULL AND source_path<>''"
    ).fetchall()
    paths = [row["source_path"] for row in rows]
    if not paths:
        return 0, 0, 0
    placeholders = ",".join("?" * len(paths))
    exact = _one(
        conn,
        f"SELECT COUNT(*) FROM assets WHERE rel_path IN ({placeholders})",
        tuple(paths),
    )
    # 目录口径用并集（UNION 去重），避免嵌套目录被重复计数。
    branches = [f"SELECT rel_path FROM assets WHERE rel_path IN ({placeholders})"]
    branch_params: list[Any] = list(paths)
    for path in paths:
        directory = os.path.dirname(path)
        if not directory:
            continue
        low, high = _prefix_range(directory)
        branches.append("SELECT rel_path FROM assets WHERE rel_path>=? AND rel_path<?")
        branch_params.extend([low, high])
    covered = _one(
        conn,
        f"SELECT COUNT(*) FROM ({' UNION '.join(branches)})",
        tuple(branch_params),
    )
    return exact, covered, len(paths)


def job_metrics(conn: sqlite3.Connection) -> dict[str, Any]:
    """返回 5 个任务各自的真实指标。"""
    cards_total = _one(conn, "SELECT COUNT(*) FROM cards")
    by_status = {
        row["status"]: int(row["n"])
        for row in conn.execute("SELECT status, COUNT(*) AS n FROM cards GROUP BY status")
    }
    assets_total = _one(conn, "SELECT COUNT(*) FROM assets")
    assets_existing = _one(conn, "SELECT COUNT(*) FROM assets WHERE exists_flag=1")
    assets_missing = assets_total - assets_existing

    numbers_total = _one(conn, "SELECT COUNT(*) FROM card_numbers")
    numbers_verified = _one(conn, "SELECT COUNT(*) FROM card_numbers WHERE verified=1")
    numbers_with_pointer = _one(
        conn,
        "SELECT COUNT(*) FROM card_numbers WHERE source_pointer IS NOT NULL AND source_pointer<>''",
    )

    proposals = {
        row["state"]: int(row["n"])
        for row in conn.execute("SELECT state, COUNT(*) AS n FROM family_proposals GROUP BY state")
    }
    exact_claimed, dir_claimed, source_paths = _claimed_assets(conn)
    orphan_by_link = _one(
        conn,
        "SELECT COUNT(*) FROM assets a WHERE a.exists_flag=1 AND NOT EXISTS "
        "(SELECT 1 FROM card_assets ca WHERE ca.asset_id=a.id)",
    )
    orphan_by_dir = max(assets_existing - dir_claimed, 0)

    scripts = _one(conn, "SELECT COUNT(*) FROM assets WHERE kind='script' AND exists_flag=1")
    tables = _one(conn, "SELECT COUNT(*) FROM assets WHERE kind='table' AND exists_flag=1")
    with_hash = _one(conn, "SELECT COUNT(*) FROM assets WHERE sha256 IS NOT NULL AND sha256<>''")
    claims = _one(conn, "SELECT COUNT(*) FROM claim")
    claim_support = _one(conn, "SELECT COUNT(*) FROM claim_support")
    manuscript_numbers = _one(conn, "SELECT COUNT(*) FROM manuscript_claims")
    manuscript_confirmed = _one(
        conn, "SELECT COUNT(*) FROM manuscript_claims WHERE status='confirmed'"
    )
    manuscript_stale = _one(conn, "SELECT COUNT(*) FROM manuscript_claims WHERE status='stale'")
    manuscript_crosschecked = _one(
        conn, "SELECT COUNT(*) FROM manuscript_claims WHERE crosscheck_verdict IS NOT NULL"
    )
    manuscript_refuted = _one(
        conn, "SELECT COUNT(*) FROM manuscript_claims WHERE crosscheck_verdict='REFUTED'"
    )
    manuscript_unbound = _one(
        conn, "SELECT COUNT(*) FROM manuscript_claims WHERE status='unbound'"
    )
    manuscript_pending = _one(
        conn,
        "SELECT COUNT(*) FROM manuscript_claims WHERE status IN ('unbound', 'stale') "
        "OR crosscheck_verdict='REFUTED'",
    )
    offline_roots = _one(conn, "SELECT COUNT(*) FROM scan_roots WHERE online=0")
    online_roots = _one(conn, "SELECT COUNT(*) FROM scan_roots WHERE online=1")

    def coverage(verified: int, total: int) -> float:
        return round(verified / total, 4) if total else 0.0

    return {
        "cards": {
            "total": cards_total,
            "by_status": by_status,
            "confirmed_by_user": _one(conn, "SELECT COUNT(*) FROM cards WHERE confirmed_by_user=1"),
            "with_source_path": _one(
                conn, "SELECT COUNT(*) FROM cards WHERE source_path IS NOT NULL AND source_path<>''"
            ),
        },
        "assets": {
            "total": assets_total,
            "existing": assets_existing,
            "missing": assets_missing,
            "scripts": scripts,
            "tables": tables,
            "with_sha256": with_hash,
        },
        "jobs": [
            {
                "id": "pending",
                "name": "待处理",
                "summary": "稿件数字里还没确认、已过期或被 crosscheck 判为不一致的",
                "metrics": {
                    "total": manuscript_pending,
                    "unbound": manuscript_unbound,
                    "stale": manuscript_stale,
                    "mismatch": manuscript_refuted,
                },
                "basis": (
                    "manuscript_claims：status in ('unbound','stale') "
                    "或 crosscheck_verdict='REFUTED'"
                ),
            },
            {
                "id": "adjudicate",
                "name": "版本裁决",
                "summary": "命名族 → 成员 → 取代者，只提议不自动改",
                "metrics": {
                    "proposals_pending": proposals.get("proposed", 0),
                    "proposals_confirmed": proposals.get("confirmed", 0),
                    "proposals_rejected": proposals.get("rejected", 0),
                    "families_total": sum(proposals.values()),
                },
                "basis": "family_proposals 按 state 分组计数",
            },
            {
                "id": "provenance",
                "name": "数字溯源",
                "summary": "每个数字挂到结果表单元格、脚本与输入文件",
                "metrics": {
                    "numbers_total": numbers_total,
                    "numbers_verified": numbers_verified,
                    "numbers_with_pointer": numbers_with_pointer,
                    "coverage": coverage(numbers_verified, numbers_total),
                    "pointer_coverage": coverage(numbers_with_pointer, numbers_total),
                    "manuscript_numbers_total": manuscript_numbers,
                    "manuscript_numbers_confirmed": manuscript_confirmed,
                    "manuscript_numbers_stale": manuscript_stale,
                },
                "basis": (
                    "card_numbers 与 manuscript_claims 全表统计；覆盖率 = 已核验数 ÷ 抽取数字总数"
                ),
            },
            {
                "id": "orphans",
                "name": "孤儿与过期",
                "summary": "没人认领的文件，以及上游变动导致的下游过期",
                "metrics": {
                    "orphan_by_link_table": orphan_by_link,
                    "orphan_by_source_path": orphan_by_dir,
                    "claimed_exact": exact_claimed,
                    "claimed_by_directory": dir_claimed,
                    "source_paths": source_paths,
                    "missing_assets": assets_missing,
                },
                "basis": "认领口径两种：card_assets 显式关联；source_path 精确匹配与目录归属",
            },
            {
                "id": "consistency",
                "name": "一致性监视",
                "summary": "稿件数字与结果表不一致处自动列出",
                "metrics": {
                    "claims": claims,
                    "claim_support": claim_support,
                    "numbers_total": numbers_total,
                    "numbers_verified": numbers_verified,
                    "manuscript_crosschecked": manuscript_crosschecked,
                    "manuscript_refuted": manuscript_refuted,
                },
                "basis": "claim / claim_support 表计数与 manuscript_claims 的 crosscheck 判定计数",
            },
            {
                "id": "delivery",
                "name": "交付包",
                "summary": "为审稿与外包生成可复现清单与哈希",
                "metrics": {
                    "claimed_assets": dir_claimed,
                    "assets_with_sha256": with_hash,
                    "assets_without_sha256": assets_existing - with_hash,
                    "offline_roots": offline_roots,
                    "online_roots": online_roots,
                },
                "basis": "认领范围内的资产数与已有 sha256 的资产数",
            },
        ],
    }
