"""运行记录与图件库的本地 REST 接口（只读看历史；新分析走 OmicsFlow 模态接口）。"""

from __future__ import annotations

import mimetypes
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response

from provenio.api import analysis_ops, figure_revision, figures_ops
from provenio.api.web import schemas_s3 as s3
from provenio.api.web.schemas_analysis import (
    AuditListResponse,
    FigureCreateRequest,
    FigureListResponse,
    FigureOut,
    FigureUpdateRequest,
    RunDetail,
    RunListResponse,
    RunTableResponse,
    StyleListResponse,
)
from provenio.registry import runs as runs_repo

MEDIA_TYPES = {"svg": "image/svg+xml", "pdf": "application/pdf", "png": "image/png"}


def register_analysis_routes(
    app: FastAPI, *, db, data_dir: str, crosscheck_root: str | None = None
) -> None:
    def _conn():
        return db()

    @app.get("/api/styles", response_model=StyleListResponse, tags=["图件"])
    def api_styles() -> dict[str, Any]:
        return {"items": figures_ops.styles()}

    @app.get("/api/runs", response_model=RunListResponse, tags=["分析"])
    def api_list_runs(
        dataset_id: int | None = None, limit: int = Query(50, ge=1, le=200)
    ) -> dict[str, Any]:
        conn = _conn()
        try:
            items = runs_repo.list_runs(conn, dataset_id=dataset_id, limit=limit)
        finally:
            conn.close()
        return {"count": len(items), "items": items}

    @app.get("/api/runs/{run_id}", response_model=RunDetail, tags=["分析"])
    def api_get_run(run_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            run = runs_repo.get_run(conn, run_id)
        finally:
            conn.close()
        if run is None:
            raise HTTPException(status_code=404, detail=f"运行记录 {run_id} 不存在")
        return run

    @app.delete("/api/runs/{run_id}", tags=["分析"])
    def api_delete_run(run_id: int) -> dict[str, bool]:
        conn = _conn()
        try:
            ok = analysis_ops.delete_run(conn, data_dir, run_id)
        finally:
            conn.close()
        if not ok:
            raise HTTPException(status_code=404, detail=f"运行记录 {run_id} 不存在")
        return {"ok": True}

    @app.get(
        "/api/runs/{run_id}/tables/{table_name}", response_model=RunTableResponse, tags=["分析"]
    )
    def api_run_table(run_id: int, table_name: str) -> dict[str, Any]:
        conn = _conn()
        try:
            return analysis_ops.table_preview(conn, data_dir, run_id, table_name)
        except analysis_ops.AnalysisError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/runs/{run_id}/files/{rel_path:path}", tags=["分析"])
    def api_run_file(run_id: int, rel_path: str) -> FileResponse:
        try:
            path = analysis_ops.run_file(data_dir, run_id, rel_path)
        except analysis_ops.AnalysisError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        media = MEDIA_TYPES.get(path.suffix.lstrip(".").lower())
        if media is None:
            media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return FileResponse(path, media_type=media)

    # ---- 图件库 ----
    @app.get("/api/figures", response_model=FigureListResponse, tags=["图件"])
    def api_list_figures(
        query: str | None = None,
        dataset_id: int | None = None,
        style: str | None = None,
        limit: int = Query(100, ge=1, le=300),
    ) -> dict[str, Any]:
        conn = _conn()
        try:
            items = figures_ops.list_figures(
                conn, query=query, dataset_id=dataset_id, style=style, limit=limit
            )
        finally:
            conn.close()
        return {"count": len(items), "items": items}

    @app.post("/api/figures", response_model=FigureOut, tags=["图件"])
    def api_create_figure(payload: FigureCreateRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            return figures_ops.save_figure(conn, data_dir, payload.model_dump())
        except figures_ops.FigureError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/figures/{figure_id}", response_model=FigureOut, tags=["图件"])
    def api_get_figure(figure_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            return figures_ops.get_figure(conn, figure_id)
        except figures_ops.FigureError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.patch("/api/figures/{figure_id}", response_model=FigureOut, tags=["图件"])
    def api_update_figure(figure_id: int, payload: FigureUpdateRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            return figures_ops.update_figure(
                conn, data_dir, figure_id, payload.model_dump(exclude_unset=True)
            )
        except figures_ops.FigureError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.delete("/api/figures/{figure_id}", tags=["图件"])
    def api_delete_figure(figure_id: int) -> dict[str, bool]:
        conn = _conn()
        try:
            ok = figures_ops.delete_figure(conn, figure_id)
        finally:
            conn.close()
        if not ok:
            raise HTTPException(status_code=404, detail=f"图件 {figure_id} 不存在")
        return {"ok": True}

    @app.post(
        "/api/figures/{figure_id}/revise",
        response_model=s3.FigureReviseOut,
        tags=["图件"],
    )
    def api_revise_figure(figure_id: int, payload: s3.FigureReviseRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            selection = payload.selection.model_dump() if payload.selection else None
            return figures_ops.revise_figure(
                conn, data_dir, figure_id, instruction=payload.instruction, selection=selection
            )
        except (figures_ops.FigureError, figure_revision.RevisionError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get(
        "/api/figures/{figure_id}/revisions",
        response_model=s3.FigureRevisionList,
        tags=["图件"],
    )
    def api_list_figure_revisions(figure_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            items = figures_ops.list_revisions(conn, figure_id)
        except figures_ops.FigureError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()
        return {"count": len(items), "items": items}

    @app.get("/api/figures/{figure_id}/render", tags=["图件"])
    def api_render_figure(
        figure_id: int,
        format: str = Query("svg"),
        style: str | None = None,
        width_mm: float | None = Query(None, ge=20, le=500),
        download: bool = False,
    ) -> Response:
        conn = _conn()
        try:
            data, filename = figures_ops.render_figure(
                conn, data_dir, figure_id, fmt=format, style=style, width_mm=width_mm
            )
        except figures_ops.FigureError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'} if download else {}
        return Response(content=data, media_type=MEDIA_TYPES[format], headers=headers)

    @app.get("/api/audit", response_model=AuditListResponse, tags=["审计账本"])
    def api_audit(
        entity_type: str | None = None,
        entity_id: int | None = None,
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        conn = _conn()
        try:
            items = runs_repo.list_audit(
                conn, entity_type=entity_type, entity_id=entity_id, limit=limit
            )
        finally:
            conn.close()
        return {"count": len(items), "items": items}
