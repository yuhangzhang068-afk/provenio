"""PW-W1 数据工作台的 REST 路由（挂到主应用上，避免 app.py 继续变长）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException

from provenio.api import datasets_ops
from provenio.api.web.schemas_datasets import (
    DatasetDetail,
    DatasetListResponse,
    DatasetMetadataRequest,
    RegisterDatasetPathRequest,
    UpdateRowsRequest,
    UploadDatasetRequest,
)


def register_dataset_routes(app: FastAPI, *, db, data_dir: str | Path) -> None:

    @app.get("/api/datasets", response_model=DatasetListResponse, tags=["数据"])
    def api_list_datasets() -> dict[str, Any]:
        conn = db()
        try:
            return datasets_ops.list_datasets(conn)
        finally:
            conn.close()

    @app.post("/api/datasets", response_model=DatasetDetail, tags=["数据"])
    def api_upload_dataset(payload: UploadDatasetRequest) -> dict[str, Any]:
        conn = db()
        try:
            return datasets_ops.register_base64(conn, data_dir, payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/datasets/from-path", response_model=DatasetDetail, tags=["数据"])
    def api_register_dataset_path(payload: RegisterDatasetPathRequest) -> dict[str, Any]:
        conn = db()
        try:
            return datasets_ops.register_path(conn, data_dir, payload.path, payload.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/datasets/{dataset_id}", response_model=DatasetDetail, tags=["数据"])
    def api_dataset_detail(dataset_id: int, version_id: int | None = None) -> dict[str, Any]:
        conn = db()
        try:
            detail = datasets_ops.dataset_detail(conn, dataset_id, version_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()
        if detail is None:
            raise HTTPException(status_code=404, detail=f"数据集 {dataset_id} 不存在")
        return detail

    @app.patch("/api/datasets/{dataset_id}", response_model=DatasetDetail, tags=["数据"])
    def api_update_dataset(dataset_id: int, payload: DatasetMetadataRequest) -> dict[str, Any]:
        conn = db()
        try:
            detail = datasets_ops.update_metadata(
                conn, dataset_id, payload.model_dump(exclude_none=True)
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
        if detail is None:
            raise HTTPException(status_code=404, detail=f"数据集 {dataset_id} 不存在")
        return detail

    @app.post("/api/datasets/{dataset_id}/rows", response_model=DatasetDetail, tags=["数据"])
    def api_update_dataset_rows(dataset_id: int, payload: UpdateRowsRequest) -> dict[str, Any]:
        conn = db()
        try:
            return datasets_ops.update_rows(
                conn, data_dir, dataset_id, payload.columns, payload.rows, payload.note
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
