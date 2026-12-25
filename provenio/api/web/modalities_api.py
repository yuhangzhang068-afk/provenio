"""OmicsFlow 模态运行、交付包检查与决策账本联动接口（S5 Track B / R1）。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from provenio.adapters import gate_guard, omicsflow_modalities
from provenio.adapters.omicsflow_contract import DeliveryContractError, inspect_package
from provenio.api import decision_ops
from provenio.api.modality_run import execute_modality_run
from provenio.registry import runs as runs_repo


class InspectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    package_dir: str


class ModalityGateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = "auto"
    config_path: str = ""
    project_dir: str = ""
    table_path: str = ""
    group_column: str = ""
    out_dir: str = ""


class ModalityRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    modality: str
    input_path: str
    out_dir: str = ""
    dataset_id: int | None = None
    hub_file_id: int | None = None
    group_column: str = ""
    name: str = ""
    extra_args: list[str] = Field(default_factory=list)
    gate: ModalityGateRequest | None = None


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_path: str
    group_column: str = ""


PACKAGE_MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".tsv": "text/tab-separated-values; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
}
REPORT_CANDIDATES = (
    "report.html",
    "99.Report/report.html",
    "6.Report/report.html",
    "amplicon_report.md",
)


def _package_dir_for_run(conn, run_id: int) -> Path:
    run = runs_repo.get_run(conn, int(run_id))
    if run is None or not str(run.get("recipe_id") or "").startswith("omicsflow_"):
        raise HTTPException(status_code=404, detail="模态运行不存在")
    package_dir = (run.get("params") or {}).get("package_dir")
    if not package_dir:
        raise HTTPException(status_code=404, detail="运行没有记录交付包目录")
    package = Path(package_dir).expanduser().resolve()
    if not package.is_dir():
        raise HTTPException(status_code=404, detail=f"交付包目录不存在：{package}")
    return package


def _report_file(package: Path) -> Path | None:
    for candidate in REPORT_CANDIDATES:
        path = package / candidate
        if path.is_file():
            return path
    return None


def _fingerprint_dir(path: Path) -> str:
    """目录输入指纹：只取文件名、大小与修改时间，不读取大文件内容。"""
    digest = hashlib.sha256()
    if path.is_file():
        digest.update(path.name.encode())
        digest.update(str(path.stat().st_size).encode())
        return digest.hexdigest()
    for item in sorted(path.rglob("*")):
        if item.is_file():
            stat = item.stat()
            digest.update(
                f"{item.relative_to(path).as_posix()}:{stat.st_size}:{stat.st_mtime_ns}".encode()
            )
    return digest.hexdigest()


def register_modality_routes(
    app: FastAPI, *, db, data_dir: str, crosscheck_root: str | None = None
) -> None:
    @app.get("/api/omicsflow/modalities", tags=["组学模态"])
    def api_modalities() -> dict[str, Any]:
        return {
            "items": omicsflow_modalities.probe_modalities(),
            "biodataguard": gate_guard.probe_biodataguard(),
            "engines": ["biodataguard", "omicsflow_validate", "builtin_table"],
        }

    @app.get("/api/omicsflow/public-sample", tags=["组学模态"])
    def api_public_sample() -> dict[str, Any]:
        return omicsflow_modalities.public_amplicon_dataset()

    @app.post("/api/omicsflow/profile", tags=["组学模态"])
    def api_profile(payload: ProfileRequest) -> dict[str, Any]:
        try:
            return omicsflow_modalities.profile_input(payload.input_path, payload.group_column)
        except omicsflow_modalities.ModalityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/omicsflow/inspect", tags=["组学模态"])
    def api_inspect(payload: InspectRequest) -> dict[str, Any]:
        try:
            return inspect_package(payload.package_dir)
        except DeliveryContractError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/omicsflow/gate", tags=["组学模态"])
    def api_gate(payload: ModalityGateRequest) -> dict[str, Any]:
        try:
            return gate_guard.run_gate(
                mode=payload.mode,
                config_path=payload.config_path,
                project_dir=payload.project_dir,
                table_path=payload.table_path,
                group_column=payload.group_column,
                out_dir=payload.out_dir,
            )
        except gate_guard.GateError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/omicsflow/run", tags=["组学模态"])
    def api_modality_run(payload: ModalityRunRequest) -> dict[str, Any]:
        conn = db()
        try:
            gate = payload.gate.model_dump() if payload.gate is not None else None
            return execute_modality_run(
                conn,
                modality=payload.modality,
                input_path=payload.input_path,
                out_dir=payload.out_dir,
                dataset_id=payload.dataset_id,
                group_column=payload.group_column,
                name=payload.name,
                extra_args=payload.extra_args,
                gate=gate,
                hub_file_id=payload.hub_file_id,
                data_dir=data_dir,
                crosscheck_root=crosscheck_root,
            )
        finally:
            conn.close()

    @app.get("/api/omicsflow/runs/{run_id}/figures/{index}", tags=["组学模态"])
    def api_modality_figure(run_id: int, index: int) -> FileResponse:
        conn = db()
        try:
            run = runs_repo.get_run(conn, int(run_id))
        finally:
            conn.close()
        if run is None or not str(run.get("recipe_id") or "").startswith("omicsflow_"):
            raise HTTPException(status_code=404, detail="模态运行不存在")
        package_dir = (run.get("params") or {}).get("package_dir")
        if not package_dir:
            raise HTTPException(status_code=404, detail="运行没有记录交付包目录")
        try:
            pkg = inspect_package(package_dir)
        except DeliveryContractError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        figures = pkg.get("figures") or []
        if not figures:
            discovered = sorted(p for p in Path(package_dir).rglob("*.png") if p.is_file())
            figures = [{"file_png": str(p)} for p in discovered]
        if index < 0 or index >= len(figures):
            raise HTTPException(status_code=404, detail="图件不存在")
        png = Path(figures[index].get("file_png") or "")
        if not png.is_file():
            raise HTTPException(status_code=404, detail="图件 PNG 文件缺失")
        return FileResponse(png, media_type="image/png")

    @app.get("/api/omicsflow/runs/{run_id}/package", tags=["组学模态"])
    def api_modality_package(run_id: int) -> dict[str, Any]:
        conn = db()
        try:
            package = _package_dir_for_run(conn, run_id)
        finally:
            conn.close()
        files = [
            {"path": path.relative_to(package).as_posix(), "size": path.stat().st_size}
            for path in sorted(package.rglob("*"))
            if path.is_file()
        ]
        report = _report_file(package)
        return {
            "run_id": int(run_id),
            "package_dir": str(package),
            "file_count": len(files),
            "files": files[:500],
            "report_path": report.relative_to(package).as_posix() if report else "",
            "report_url": f"/api/omicsflow/runs/{run_id}/report" if report else "",
        }

    @app.get("/api/omicsflow/runs/{run_id}/package/{rel_path:path}", tags=["组学模态"])
    def api_modality_package_file(run_id: int, rel_path: str) -> FileResponse:
        conn = db()
        try:
            package = _package_dir_for_run(conn, run_id)
        finally:
            conn.close()
        target = (package / rel_path).resolve()
        try:
            target.relative_to(package)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="文件不在交付包内") from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="交付包文件不存在")
        media_type = PACKAGE_MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
        return FileResponse(target, media_type=media_type)

    @app.get("/api/omicsflow/runs/{run_id}/report", tags=["组学模态"])
    def api_modality_report(run_id: int) -> FileResponse:
        conn = db()
        try:
            package = _package_dir_for_run(conn, run_id)
        finally:
            conn.close()
        report = _report_file(package)
        if report is None:
            raise HTTPException(status_code=404, detail="该交付包没有报告文件")
        media_type = PACKAGE_MEDIA_TYPES.get(report.suffix.lower(), "text/plain; charset=utf-8")
        return FileResponse(report, media_type=media_type)

    @app.get("/api/omicsflow/decisions/{run_id}", tags=["决策账本"])
    def api_run_decisions(run_id: int) -> dict[str, Any]:
        conn = db()
        try:
            items = decision_ops.list_decisions(conn, run_id=int(run_id), limit=200)
            return {
                "count": len(items),
                "items": items,
                "markdown": decision_ops.decisions_markdown(conn, int(run_id)),
            }
        finally:
            conn.close()
