"""结果对比、报告、静态站点与批注的本地 REST 接口（PW-W4）。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse, Response

from provenio.api import report_ops
from provenio.api.web.schemas_reports import (
    AnnotationListResponse,
    CompareOut,
    CompareRequest,
    ReportCreateRequest,
    ReportListResponse,
    ReportOut,
    ReportUpdateRequest,
    SiteExportOut,
)
from provenio.registry import reports as repo

MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".csv": "text/csv; charset=utf-8",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".sha256": "text/plain; charset=utf-8",
}


def register_report_routes(app: FastAPI, *, db, data_dir: str) -> None:
    def _conn():
        return db()

    def _with_html(report: dict[str, Any]) -> dict[str, Any]:
        html = report_ops.render_markdown_html(report.get("content_md", ""))
        return {**report, "content_html": html}

    @app.get("/figures/{filename}", include_in_schema=False)
    def api_report_figure_preview(filename: str) -> FileResponse:
        m = re.match(r"^fig_(\d+)_([^/\\]+)$", filename)
        if not m:
            raise HTTPException(status_code=404, detail="图件不存在")
        run_id, fname = m.group(1), m.group(2)
        base = (Path(data_dir) / "runs" / run_id / "figures").resolve()
        target = (base / fname).resolve()
        if base not in target.parents or not target.is_file():
            raise HTTPException(status_code=404, detail="图件不存在")
        media = MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
        return FileResponse(target, media_type=media)

    @app.post("/api/compare-runs", response_model=CompareOut, tags=["结果与报告"])
    def api_compare(payload: CompareRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            return report_ops.compare_runs(conn, data_dir, payload.run_ids)
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/reports", response_model=ReportListResponse, tags=["结果与报告"])
    def api_list_reports(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        conn = _conn()
        try:
            items = [_with_html(item) for item in repo.list_reports(conn, limit)]
        finally:
            conn.close()
        return {"count": len(items), "items": items}

    @app.post("/api/reports", response_model=ReportOut, tags=["结果与报告"])
    def api_create_report(payload: ReportCreateRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            created = report_ops.create_report(
                conn,
                data_dir,
                title=payload.title,
                run_ids=payload.run_ids,
                share=payload.share,
            )
            return _with_html(created)
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/reports/{report_id}", response_model=ReportOut, tags=["结果与报告"])
    def api_get_report(report_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            report = repo.get_report(conn, report_id)
        finally:
            conn.close()
        if report is None:
            raise HTTPException(status_code=404, detail=f"报告 #{report_id} 不存在")
        return _with_html(report)

    @app.patch("/api/reports/{report_id}", response_model=ReportOut, tags=["结果与报告"])
    def api_update_report(report_id: int, payload: ReportUpdateRequest) -> dict[str, Any]:
        conn = _conn()
        try:
            return _with_html(
                report_ops.regenerate_report(
                    conn, data_dir, report_id, payload.model_dump(exclude_none=True)
                )
            )
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.delete("/api/reports/{report_id}", tags=["结果与报告"])
    def api_delete_report(report_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            ok = repo.delete_report(conn, report_id)
        finally:
            conn.close()
        if not ok:
            raise HTTPException(status_code=404, detail=f"报告 #{report_id} 不存在")
        return {"ok": True}

    @app.post("/api/reports/{report_id}/site", response_model=SiteExportOut, tags=["结果与报告"])
    def api_export_site(report_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            return report_ops.export_site(conn, data_dir, report_id)
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/reports/{report_id}/site", tags=["结果与报告"])
    def api_site_index(report_id: int) -> RedirectResponse:
        try:
            report_ops.site_file(data_dir, report_id, "index.html")
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        # 跳到带结尾斜杠的 index.html，使页面内 figures/... 相对路径在接口访问时也成立
        return RedirectResponse(url=f"/api/reports/{report_id}/site/index.html")

    @app.get("/api/reports/{report_id}/site/{rel_path:path}", tags=["结果与报告"])
    def api_site_file(report_id: int, rel_path: str) -> FileResponse:
        try:
            path = report_ops.site_file(data_dir, report_id, rel_path)
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        media = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, media_type=media)

    @app.get("/api/reports/{report_id}/crate", tags=["结果与报告"])
    def api_crate(report_id: int) -> Response:
        conn = _conn()
        try:
            data, filename = report_ops.crate_zip(conn, data_dir, report_id)
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )

    @app.get(
        "/api/reports/{report_id}/annotations",
        response_model=AnnotationListResponse,
        tags=["结果与报告"],
    )
    def api_list_annotations(report_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            if repo.get_report(conn, report_id) is None:
                raise HTTPException(status_code=404, detail=f"报告 #{report_id} 不存在")
            items = repo.list_annotations(conn, report_id)
        finally:
            conn.close()
        return {"count": len(items), "items": items}

    @app.post(
        "/api/reports/{report_id}/annotations",
        response_model=AnnotationListResponse,
        tags=["结果与报告"],
    )
    def api_import_annotations(
        report_id: int, payload: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        items: Any = payload.get("annotations", []) if isinstance(payload, dict) else []
        if isinstance(payload, dict) and isinstance(payload.get("content"), str):
            try:
                parsed = json.loads(payload["content"])
            except json.JSONDecodeError as exc:
                raise HTTPException(status_code=400, detail="批注 JSON 无法解析") from exc
            items = parsed.get("annotations", []) if isinstance(parsed, dict) else parsed
        conn = _conn()
        try:
            result = report_ops.import_annotations(conn, report_id, list(items or []))
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
        return {"count": len(result), "items": result}
