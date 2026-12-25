"""分析决策账本：每次分析为什么这样做（阈值、排除样本、方法更换）随结果卡展示。"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


class DecisionError(ValueError):
    """决策记录校验失败。"""


def _now() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def add_decision(
    conn: sqlite3.Connection,
    *,
    run_id: int = 0,
    dataset_id: int = 0,
    kind: str = "analysis",
    summary: str,
    reason: str = "",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    summary = (summary or "").strip()
    if not summary:
        raise DecisionError("请填写决策摘要（为什么这样做）")
    if kind not in {"analysis", "threshold", "exclude_sample", "method", "other"}:
        raise DecisionError(
            "决策类型只能是 analysis / threshold / exclude_sample / method / other"
        )
    cur = conn.execute(
        "INSERT INTO decision_ledger(run_id, dataset_id, kind, summary, reason,"
        " params_json, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (
            int(run_id or 0),
            int(dataset_id or 0),
            kind,
            summary[:400],
            (reason or "").strip()[:2000],
            json.dumps(params or {}, ensure_ascii=False),
            _now(),
        ),
    )
    conn.commit()
    return get_decision(conn, int(cur.lastrowid)) or {}


def _row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        item["params"] = json.loads(item.pop("params_json") or "{}")
    except json.JSONDecodeError:
        item["params"] = {}
    return item


def get_decision(conn: sqlite3.Connection, decision_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM decision_ledger WHERE id=?", (int(decision_id),)).fetchone()
    return _row(row) if row is not None else None


def list_decisions(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    dataset_id: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    args: list[Any] = []
    if run_id is not None:
        clauses.append("run_id=?")
        args.append(int(run_id))
    if dataset_id is not None:
        clauses.append("dataset_id=?")
        args.append(int(dataset_id))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM decision_ledger{where} ORDER BY id DESC LIMIT ?",
        (*args, min(max(int(limit), 1), 500)),
    ).fetchall()
    return [_row(row) for row in rows]


def decisions_markdown(conn: sqlite3.Connection, run_id: int) -> str:
    items = list_decisions(conn, run_id=run_id, limit=200)
    if not items:
        return ""
    lines = ["## 决策账本（为什么这样做）", ""]
    for item in reversed(items):
        lines.append(f"- **{item['summary']}**（{item['kind']}，{item['created_at']}）")
        if item.get("reason"):
            lines.append(f"  - 依据：{item['reason']}")
        if item.get("params"):
            lines.append(f"  - 参数：`{json.dumps(item['params'], ensure_ascii=False)}`")
    return "\n".join(lines) + "\n"


def auto_record_from_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    recipe_name: str,
    params: dict[str, Any],
    dataset_id: int = 0,
    modality: str = "",
    engine: str = "",
) -> dict[str, Any]:
    """运行成功后自动写一条决策记录：把本次参数与引擎固定下来，供之后解释。"""
    shown = {k: params[k] for k in sorted(params) if params[k] not in (None, "", [])}
    summary = (
        f"{recipe_name or modality or '分析'} 使用参数 {json.dumps(shown, ensure_ascii=False)}"
    )
    reason = (
        "运行成功后自动记录：阈值、分组列与引擎版本以本次参数为准；"
        "修改任一参数需重新运行并新增一条决策。"
    )
    return add_decision(
        conn,
        run_id=run_id,
        dataset_id=dataset_id,
        kind="analysis",
        summary=summary,
        reason=reason,
        params={"params": shown, "modality": modality, "engine": engine},
    )
