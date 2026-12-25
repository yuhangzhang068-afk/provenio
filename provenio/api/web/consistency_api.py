"""一致性状态接口（W7）：/api/consistency。"""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from provenio.api import consistency_ops


class EntityStatus(BaseModel):
    status: str
    label: str
    reason: str = ""
    audit_logged: bool = False


class ConsistencyResponse(BaseModel):
    datasets: dict[str, EntityStatus]
    runs: dict[str, EntityStatus]
    figures: dict[str, EntityStatus]
    reports: dict[str, EntityStatus]
    summary: dict[str, int]


def register_consistency_routes(app: FastAPI, *, db) -> None:
    @app.get("/api/consistency-status", response_model=ConsistencyResponse, tags=["核对"])
    def api_consistency() -> dict:
        conn = db()
        try:
            return consistency_ops.compute(conn)
        finally:
            conn.close()
