"""文件区 API（S3-W12）：五类分类清单与脚本文本预览。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException

from provenio.api import files_ops
from provenio.api.web import schemas_workspace as ws


def register_file_routes(app: FastAPI, *, db: Path, data_dir: str | Path) -> None:
    def _conn():
        return db()

    @app.get("/api/files", tags=["文件区"], response_model=ws.FileListOut)
    def api_list_files(category: str = "all") -> dict[str, Any]:
        conn = _conn()
        try:
            return files_ops.list_files(conn, data_dir, category=category)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            conn.close()

    @app.get("/api/files/text", tags=["文件区"], response_model=ws.FileTextOut)
    def api_file_text(path: str) -> dict[str, Any]:
        try:
            return files_ops.read_text_file(data_dir, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
