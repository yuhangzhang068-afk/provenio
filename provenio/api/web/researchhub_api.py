# ruff: noqa: E501
"""个人研究数据台账 API：只读扫描、问题清单、最新版、来龙去脉与图-数据-章节确认。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from provenio.api import hub_views, knowledge_ops, researchhub_ops
from provenio.api.modality_run import execute_modality_run


class HubScanRequest(BaseModel):
    root: str | None = None


class HubLinkConfirmRequest(BaseModel):
    chapter: str | None = None


class HubFindingVerifyRequest(BaseModel):
    verified: bool = True


class HubAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    modality: str = "bulk_rnaseq"
    group_column: str = ""
    out_dir: str = ""
    use_gate: bool = False
    extra_args: list[str] = Field(default_factory=list)
    gate: dict[str, str] | None = None


def default_hub_root() -> str:
    configured = os.environ.get("PROVENIO_HUB_ROOT", "").strip()
    if configured:
        return configured
    return str(Path.home() / "研究资料")


def register_researchhub_routes(app: FastAPI, *, db, data_dir: str = "", crosscheck_root: str | None = None) -> None:
    @app.post("/api/researchhub/scan", tags=["研究数据台账"])
    def api_hub_scan(payload: HubScanRequest | None = None) -> dict[str, Any]:
        root = (payload.root if payload and payload.root else "").strip() or default_hub_root()
        root_path = Path(root).expanduser()
        if not root_path.is_dir():
            raise HTTPException(status_code=400, detail=f"扫描目录不存在：{root}")
        conn = db()
        try:
            summary = researchhub_ops.scan_and_store(conn, root_path)
            try:
                summary["knowledge_indexed"] = knowledge_ops.import_hub_notes(conn)
            except Exception as exc:  # 知识库导入失败不应让扫描失败
                summary["knowledge_indexed"] = {"error": str(exc)[:160]}
            return summary
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"扫描失败：{exc}") from exc
        finally:
            conn.close()

    @app.get("/api/researchhub/overview", tags=["研究数据台账"])
    def api_hub_overview() -> dict[str, Any]:
        conn = db()
        try:
            result = researchhub_ops.overview(conn)
        finally:
            conn.close()
        result["default_root"] = default_hub_root()
        return result

    @app.get("/api/researchhub/tree", tags=["研究数据台账"])
    def api_hub_tree() -> dict[str, Any]:
        conn = db()
        try:
            return researchhub_ops.directory_tree(conn)
        finally:
            conn.close()

    @app.get("/api/researchhub/files", tags=["研究数据台账"])
    def api_hub_files(
        category: str = Query(""),
        q: str = Query(""),
        dir: str = Query(""),
        limit: int = Query(200, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict[str, Any]:
        conn = db()
        try:
            return researchhub_ops.list_files(
                conn, category=category, q=q, dir_path=dir, limit=limit, offset=offset
            )
        finally:
            conn.close()

    @app.get("/api/researchhub/findings", tags=["研究数据台账"])
    def api_hub_findings(kind: str = Query(""), limit: int = Query(200, ge=1, le=500)) -> dict[str, Any]:
        conn = db()
        try:
            return researchhub_ops.list_findings(conn, kind=kind, limit=limit)
        finally:
            conn.close()

    @app.post("/api/researchhub/findings/{finding_id}/verify", tags=["研究数据台账"])
    def api_hub_verify_finding(
        finding_id: int, payload: HubFindingVerifyRequest
    ) -> dict[str, Any]:
        conn = db()
        try:
            updated = researchhub_ops.verify_finding(conn, finding_id, verified=payload.verified)
        finally:
            conn.close()
        if updated is None:
            raise HTTPException(status_code=404, detail=f"问题 #{finding_id} 不存在")
        return updated

    @app.get("/api/researchhub/links", tags=["研究数据台账"])
    def api_hub_links(status: str = Query(""), limit: int = Query(200, ge=1, le=500)) -> dict[str, Any]:
        conn = db()
        try:
            return researchhub_ops.list_links(conn, status=status, limit=limit)
        finally:
            conn.close()

    @app.post("/api/researchhub/links/{link_id}/confirm", tags=["研究数据台账"])
    def api_hub_confirm_link(link_id: int, payload: HubLinkConfirmRequest) -> dict[str, Any]:
        conn = db()
        try:
            updated = researchhub_ops.confirm_link(conn, link_id, chapter=payload.chapter)
        finally:
            conn.close()
        if updated is None:
            raise HTTPException(status_code=404, detail=f"对照关系 #{link_id} 不存在")
        return updated

    @app.get("/api/researchhub/provenance/{file_id}", tags=["研究数据台账"])
    def api_hub_provenance(file_id: int) -> dict[str, Any]:
        import json

        conn = db()
        try:
            result = researchhub_ops.provenance(conn, file_id)
            if result is not None:
                result["knowledge"] = knowledge_ops.related_entries(
                    conn, file_id=file_id, task_no=result["file"].get("task_no") or "", limit=8
                )
                runs = []
                for row in conn.execute(
                    "SELECT id, recipe_id, recipe_name, status, params_json, input_sha256 FROM analysis_runs ORDER BY id DESC LIMIT 300"
                ).fetchall():
                    try:
                        params = json.loads(row["params_json"] or "{}")
                    except (ValueError, TypeError):
                        continue
                    if params.get("hub_file_id") == int(file_id):
                        runs.append(
                            {
                                "run_id": int(row["id"]),
                                "recipe_id": row["recipe_id"],
                                "recipe_name": row["recipe_name"],
                                "status": row["status"],
                                "input_sha256": row["input_sha256"],
                                "hub_file_path": params.get("hub_file_path") or "",
                            }
                        )
                result["runs"] = runs[:10]
        finally:
            conn.close()
        if result is None:
            raise HTTPException(status_code=404, detail=f"文件 #{file_id} 不存在")
        return result

    @app.get("/api/researchhub/latest", tags=["研究数据台账"])
    def api_hub_latest(q: str = Query(..., min_length=1)) -> dict[str, Any]:
        conn = db()
        try:
            return researchhub_ops.latest_versions(conn, q)
        finally:
            conn.close()

    @app.get("/api/researchhub/raw-view", tags=["研究数据台账"])
    def api_hub_raw_view(limit: int = Query(300, ge=1, le=1000)) -> dict[str, Any]:
        conn = db()
        try:
            return hub_views.raw_view(conn, limit=limit)
        finally:
            conn.close()

    @app.get("/api/researchhub/table/{file_id}", tags=["研究数据台账"])
    def api_hub_table(
        file_id: int,
        column: str = Query(""),
        q: str = Query(""),
    ) -> dict[str, Any]:
        conn = db()
        try:
            payload, _frame = hub_views.table_data(conn, file_id, column=column, q=q)
            return payload
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/researchhub/table/{file_id}/export", tags=["研究数据台账"])
    def api_hub_table_export(
        file_id: int, column: str = Query(""), q: str = Query("")
    ) -> StreamingResponse:
        conn = db()
        try:
            text = hub_views.table_export_csv(conn, file_id, column=column, q=q)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()
        return StreamingResponse(
            iter([text.encode("utf-8-sig")]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="hub_table_{file_id}.csv"'},
        )

    @app.get("/api/researchhub/image/{file_id}", tags=["研究数据台账"])
    def api_hub_image(file_id: int) -> FileResponse:
        conn = db()
        try:
            target = hub_views.image_target(conn, file_id)
        finally:
            conn.close()
        if target is None:
            raise HTTPException(status_code=404, detail="图件不在最新快照里或文件缺失")
        path, media = target
        return FileResponse(path, media_type=media)

    @app.get("/api/researchhub/search", tags=["研究数据台账"])
    def api_hub_search(q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
        conn = db()
        try:
            return hub_views.combined_search(conn, q, limit=limit)
        finally:
            conn.close()

    @app.post("/api/researchhub/files/{file_id}/analyze", tags=["研究数据台账"])
    def api_hub_analyze(file_id: int, payload: HubAnalyzeRequest) -> dict[str, Any]:
        conn = db()
        try:
            gate = payload.gate or None
            if payload.use_gate and gate is None:
                scan = conn.execute("SELECT id FROM hub_scans ORDER BY id DESC LIMIT 1").fetchone()
                if scan is None:
                    raise HTTPException(status_code=400, detail="台账尚未扫描")
                row = conn.execute(
                    "SELECT abs_path FROM hub_files WHERE scan_id=? AND id=?", (int(scan["id"]), int(file_id))
                ).fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail="文件不在最新台账快照里")
                gate = {"mode": "auto", "table_path": row["abs_path"], "group_column": payload.group_column}
            return execute_modality_run(
                conn,
                modality=payload.modality,
                input_path="",
                out_dir=payload.out_dir,
                group_column=payload.group_column,
                extra_args=payload.extra_args,
                gate=gate,
                hub_file_id=file_id,
                data_dir=data_dir,
                crosscheck_root=crosscheck_root,
            )
        finally:
            conn.close()
