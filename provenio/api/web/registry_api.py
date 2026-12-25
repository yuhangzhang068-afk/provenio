"""数据登记簿、版本族与老师项目站点 REST 接口（S5 Track A）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from provenio.api import registry_ops, version_ops


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str
    content_base64: str
    name: str
    batch: str = ""
    collected_at: str = ""
    storage_location: str = ""
    storage_kind: str = "local"
    is_offline: bool = False
    source: str = ""
    license: str = ""
    note: str = ""
    description: str = ""


class PublicImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accession: str = ""
    local_dir: str = ""
    name: str = ""
    license: str = ""
    batch: str = ""
    storage_location: str = ""
    storage_kind: str = "external"
    is_offline: bool = False


class MarkFinalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_id: int | None = None
    asset_name: str | None = None
    basis: str = ""


class TeacherSiteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: int | None = None


def register_registry_routes(app: FastAPI, *, db, data_dir: str) -> None:
    @app.get("/api/registry", tags=["数据登记簿"])
    def api_registry() -> dict[str, Any]:
        conn = db()
        try:
            return registry_ops.registry_overview(conn, data_dir)
        finally:
            conn.close()

    @app.post("/api/registry/batches", tags=["数据登记簿"])
    def api_register_batch(payload: BatchRequest) -> dict[str, Any]:
        conn = db()
        try:
            return registry_ops.register_batch(
                conn,
                data_dir,
                filename=payload.filename,
                content_base64=payload.content_base64,
                name=payload.name,
                batch=payload.batch,
                collected_at=payload.collected_at,
                storage_location=payload.storage_location,
                storage_kind=payload.storage_kind,
                is_offline=payload.is_offline,
                source=payload.source,
                license=payload.license,
                note=payload.note,
                description=payload.description,
            )
        except (registry_ops.RegistryError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/registry/import-public", tags=["数据登记簿"])
    def api_import_public(payload: PublicImportRequest) -> dict[str, Any]:
        conn = db()
        try:
            return registry_ops.import_public(
                conn,
                data_dir,
                accession=payload.accession,
                local_dir=payload.local_dir,
                name=payload.name,
                license=payload.license,
                batch=payload.batch,
                storage_location=payload.storage_location,
                storage_kind=payload.storage_kind,
                is_offline=payload.is_offline,
            )
        except registry_ops.RegistryError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/versions/families", tags=["版本族"])
    def api_version_families() -> dict[str, Any]:
        conn = db()
        try:
            return version_ops.list_version_families(conn)
        finally:
            conn.close()

    @app.post("/api/versions/families/{family_name}/final", tags=["版本族"])
    def api_mark_final(family_name: str, payload: MarkFinalRequest) -> dict[str, Any]:
        conn = db()
        try:
            return version_ops.mark_final(
                conn,
                family_name,
                card_id=payload.card_id,
                asset_name=payload.asset_name,
                basis=payload.basis,
            )
        except version_ops.VersionFamilyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/registry/teacher-site", tags=["项目站点"])
    def api_export_teacher_site(payload: TeacherSiteRequest) -> dict[str, Any]:
        conn = db()
        try:
            return registry_ops.export_teacher_site(conn, data_dir, payload.project_id)
        finally:
            conn.close()

    @app.get("/api/registry/teacher-site/{project_id}.zip", tags=["项目站点"])
    def api_teacher_site_zip(project_id: int) -> FileResponse:
        zip_path = Path(data_dir) / "sites" / f"project-{project_id}.zip"
        if not zip_path.is_file():
            raise HTTPException(status_code=404, detail="尚未导出老师站点，请先生成")
        return FileResponse(
            zip_path,
            media_type="application/zip",
            filename=f"provenio-project-{project_id}.zip",
        )

    @app.get("/api/registry/teacher-site/{project_id}/{rel_path:path}", tags=["项目站点"])
    def api_teacher_site_file(project_id: int, rel_path: str) -> FileResponse:
        try:
            path = registry_ops.teacher_site_file(data_dir, project_id, rel_path or "index.html")
        except registry_ops.RegistryError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        media = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".png": "image/png",
            ".svg": "image/svg+xml",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, media_type=media)
