"""决策账本接口与只读智能体 HTTP / MCP 描述文件接口（S5 Track B）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from provenio.api import agent_ops, decision_ops


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: int = 0
    dataset_id: int = 0
    kind: str = "analysis"
    summary: str
    reason: str = ""
    params: dict[str, Any] = {}


def register_decision_routes(app: FastAPI, *, db) -> None:
    @app.get("/api/decisions", tags=["决策账本"])
    def api_decisions(
        run_id: int | None = None,
        dataset_id: int | None = None,
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        conn = db()
        try:
            items = decision_ops.list_decisions(
                conn, run_id=run_id, dataset_id=dataset_id, limit=limit
            )
            return {"count": len(items), "items": items}
        finally:
            conn.close()

    @app.post("/api/decisions", tags=["决策账本"])
    def api_add_decision(payload: DecisionRequest) -> dict[str, Any]:
        conn = db()
        try:
            return decision_ops.add_decision(
                conn,
                run_id=payload.run_id,
                dataset_id=payload.dataset_id,
                kind=payload.kind,
                summary=payload.summary,
                reason=payload.reason,
                params=payload.params,
            )
        except decision_ops.DecisionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()


def register_agent_routes(app: FastAPI, *, db, descriptor_path: str | Path | None = None) -> None:
    app.state.agent_descriptor_path = str(descriptor_path or "docs/mcp/provenio_readonly_mcp.json")

    @app.get("/agent/v1/health", tags=["只读智能体"])
    def agent_health() -> dict[str, Any]:
        return {"ok": True, "service": "provenio-readonly", "read_only": True}

    @app.get("/agent/v1/mcp.json", tags=["只读智能体"])
    def agent_mcp() -> dict[str, Any]:
        return agent_ops.mcp_descriptor()

    @app.get("/agent/v1/datasets", tags=["只读智能体"])
    def agent_datasets() -> dict[str, Any]:
        conn = db()
        try:
            return agent_ops.datasets_view(conn)
        finally:
            conn.close()

    @app.get("/agent/v1/runs", tags=["只读智能体"])
    def agent_runs(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        conn = db()
        try:
            return agent_ops.runs_view(conn, limit=limit)
        finally:
            conn.close()

    @app.get("/agent/v1/runs/{run_id}", tags=["只读智能体"])
    def agent_run(run_id: int) -> dict[str, Any]:
        conn = db()
        try:
            data = agent_ops.run_detail_view(conn, run_id)
        finally:
            conn.close()
        if data is None:
            raise HTTPException(status_code=404, detail=f"运行 {run_id} 不存在")
        return data

    @app.get("/agent/v1/numbers", tags=["只读智能体"])
    def agent_numbers() -> dict[str, Any]:
        conn = db()
        try:
            return agent_ops.numbers_view(conn)
        finally:
            conn.close()

    @app.get("/agent/v1/decisions", tags=["只读智能体"])
    def agent_decisions(
        run_id: int | None = None,
        dataset_id: int | None = None,
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        conn = db()
        try:
            return agent_ops.decisions_view(conn, run_id=run_id, dataset_id=dataset_id, limit=limit)
        finally:
            conn.close()


def write_mcp_descriptor(path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(agent_ops.mcp_descriptor(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
