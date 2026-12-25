# ruff: noqa: E501
"""Seal DS 需要的只读汇总：溯源带五站读数与账本时间线。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, Query

from provenio.registry.runs import list_audit


def _count(conn, sql: str, params: tuple = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def trace_band(conn) -> dict[str, Any]:
    numbers_total = _count(conn, "SELECT COUNT(*) FROM manuscript_claims")
    numbers_ok = _count(conn, "SELECT COUNT(*) FROM manuscript_claims WHERE status='confirmed'")
    numbers_stale = _count(conn, "SELECT COUNT(*) FROM manuscript_claims WHERE status='stale'")
    numbers_unbound = _count(conn, "SELECT COUNT(*) FROM manuscript_claims WHERE status='unbound'")
    numbers_conflict = _count(
        conn, "SELECT COUNT(*) FROM manuscript_claims WHERE crosscheck_verdict='REFUTED'"
    )
    runs_total = _count(conn, "SELECT COUNT(*) FROM analysis_runs")
    runs_ok = _count(conn, "SELECT COUNT(*) FROM analysis_runs WHERE status='ok'")
    runs_failed = _count(conn, "SELECT COUNT(*) FROM analysis_runs WHERE status='failed'")
    datasets_total = _count(conn, "SELECT COUNT(*) FROM datasets")
    datasets_ok = _count(
        conn, "SELECT COUNT(*) FROM datasets WHERE id IN (SELECT DISTINCT dataset_id FROM dataset_versions)"
    )
    figures_total = _count(conn, "SELECT COUNT(*) FROM figures")
    manuscripts_total = _count(conn, "SELECT COUNT(*) FROM manuscripts")
    manuscripts_final = _count(conn, "SELECT COUNT(*) FROM cards WHERE status='final'")
    return {
        "schema": "provenio.trace_band/1",
        "stations": [
            {"id": "data", "label": "数据", "path": "/registry", "total": datasets_total,
             "ok": datasets_ok, "warn": max(datasets_total - datasets_ok, 0), "bad": 0},
            {"id": "analysis", "label": "分析", "path": "/modalities", "total": runs_total,
             "ok": runs_ok, "warn": 0, "bad": runs_failed},
            {"id": "figures", "label": "图件", "path": "/figures/library", "total": figures_total,
             "ok": figures_total, "warn": 0, "bad": 0},
            {"id": "numbers", "label": "数字", "path": "/check/numbers", "total": numbers_total,
             "ok": numbers_ok, "warn": numbers_stale + numbers_unbound, "bad": numbers_conflict},
            {"id": "manuscripts", "label": "稿件", "path": "/check/versions", "total": manuscripts_total,
             "ok": manuscripts_final, "warn": max(manuscripts_total - manuscripts_final, 0), "bad": 0},
        ],
    }


def ledger_rows(
    conn, *, kind: str = "", actor: str = "", query: str = "", limit: int = 80
) -> dict[str, Any]:
    rows = list_audit(conn, limit=max(1, min(int(limit), 300)))
    events: list[dict[str, Any]] = []
    for row in rows:
        detail = row.get("detail") or {}
        event = {
            "id": row["id"],
            "source": "audit",
            "ts": row.get("created_at") or "",
            "actor": str(detail.get("actor") or detail.get("by") or "本机用户"),
            "kind": str(row.get("entity_type") or ""),
            "action": str(row.get("action") or ""),
            "entity_id": row.get("entity_id") or 0,
            "summary": str(detail.get("summary") or detail.get("reason") or detail.get("message") or ""),
            "detail": detail,
        }
        events.append(event)
    if kind:
        events = [e for e in events if kind.lower() in (e["kind"] + " " + e["action"]).lower()]
    if actor:
        events = [e for e in events if actor.lower() in e["actor"].lower()]
    if query:
        q = query.lower()
        events = [
            e for e in events
            if q in json.dumps(e, ensure_ascii=False).lower()
        ]
    return {"schema": "provenio.ledger/1", "count": len(events), "events": events}


def register_seal_routes(app: FastAPI, *, db) -> None:
    @app.get("/api/seal/trace-band", tags=["Seal DS"])
    def api_trace_band() -> dict[str, Any]:
        conn = db()
        try:
            return trace_band(conn)
        finally:
            conn.close()

    @app.get("/api/seal/ledger", tags=["Seal DS"])
    def api_ledger(
        kind: str = Query(""),
        actor: str = Query(""),
        q: str = Query(""),
        limit: int = Query(80, ge=1, le=300),
    ) -> dict[str, Any]:
        conn = db()
        try:
            return ledger_rows(conn, kind=kind, actor=actor, query=q, limit=limit)
        finally:
            conn.close()
