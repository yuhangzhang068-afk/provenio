"""执行记录页 API（S3-W12）：列表与详情。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException

from provenio.api import execution_ops
from provenio.api.web import schemas_workspace as ws


def register_execution_routes(
    app: FastAPI,
    *,
    db,
    data_dir: str | Path,
    crosscheck_root: str | Path | None = None,
) -> None:
    def _conn():
        return db()

    @app.get("/api/executions", tags=["执行记录"], response_model=ws.ExecutionListOut)
    def api_list_executions(limit: int = 50) -> dict[str, Any]:
        conn = _conn()
        try:
            return execution_ops.list_executions(conn, data_dir, limit=max(1, min(limit, 200)))
        finally:
            conn.close()

    @app.get("/api/executions/{run_id}", tags=["执行记录"], response_model=ws.ExecutionDetailOut)
    def api_get_execution(run_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            detail = execution_ops.execution_detail(conn, data_dir, run_id)
        finally:
            conn.close()
        if detail is None:
            raise HTTPException(status_code=404, detail=f"运行记录 {run_id} 不存在")
        return detail
