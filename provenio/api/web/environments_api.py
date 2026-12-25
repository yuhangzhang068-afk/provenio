"""执行环境 API（S3-W15）：列出环境、登记/删除预留远程配置、读取当前默认主环境。"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from provenio.api import execution_envs


class RemoteEnvironmentRequest(BaseModel):
    """只接受非敏感连接配置；多余字段（password/secret/token/private_key 等）直接拒绝。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=80)
    host: str = Field(..., min_length=1, max_length=200)
    port: int = Field(22, ge=1, le=65535)
    username: str = Field(..., min_length=1, max_length=80)
    credential_env: str = Field(..., min_length=2, max_length=61)
    remote_dir: str = Field(..., min_length=1, max_length=300)


class EnvironmentOut(BaseModel):
    id: int
    kind: str
    name: str
    host: str = ""
    port: int = 0
    username: str = ""
    credential_env: str = ""
    credential_note: str = ""
    remote_dir: str = ""
    enabled: bool = False
    available: bool = False
    note: str = ""
    created_at: str


class EnvironmentListOut(BaseModel):
    count: int
    items: list[EnvironmentOut] = Field(default_factory=list)


def register_environment_routes(app: FastAPI, *, db) -> None:
    def _conn():
        return db()

    @app.get("/api/environments", tags=["执行环境"], response_model=EnvironmentListOut)
    def api_environments() -> dict[str, Any]:
        conn = _conn()
        try:
            return execution_envs.list_environments(conn)
        finally:
            conn.close()

    @app.post("/api/environments", tags=["执行环境"], response_model=EnvironmentOut)
    def api_create_environment(payload: RemoteEnvironmentRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            return execution_envs.create_remote(conn, payload.model_dump())
        except execution_envs.EnvironmentError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.delete("/api/environments/{environment_id}", tags=["执行环境"])
    def api_delete_environment(environment_id: int) -> dict[str, bool]:
        conn = _conn()
        try:
            execution_envs.delete_remote(conn, environment_id)
        except execution_envs.EnvironmentError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
        return {"ok": True}
