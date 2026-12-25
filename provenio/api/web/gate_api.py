"""公开数据集目录/登记与运行 crosscheck 徽标的本地 REST 接口（S3-W11）。"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException

from provenio.adapters import omicsflow_gate
from provenio.api import datasets_ops, run_checks
from provenio.api.web.schemas_gate import (
    PublicDatasetCatalog,
    PublicDatasetRegisterOut,
    RunCheckMap,
    RunCheckOut,
)
from provenio.registry import datasets as ds_repo
from provenio.registry import runs as runs_repo


def _check_out(check: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": int(check["run_id"]),
        "status": str(check["status"]),
        "verified": int(check["verified"]),
        "total": int(check["total"]),
        "detail": check.get("detail") or {},
        "checked_at": str(check.get("checked_at") or ""),
    }


def register_gate_routes(
    app: FastAPI,
    *,
    db,
    data_dir: str,
    crosscheck_root: str | None = None,
    repo: str | None = None,
    executable: str | None = None,
) -> None:
    def _conn():
        return db()

    def _registered_ids(conn, public_id: str) -> tuple[int | None, int | None]:
        counts_id: int | None = None
        design_id: int | None = None
        batch = f"示例公开数据集：{public_id}"
        for meta in ds_repo.list_datasets(conn):
            if str(meta.get("batch") or "") != batch:
                continue
            name = str(meta.get("name") or "")
            if "分组表" in name and design_id is None:
                design_id = int(meta["id"])
            elif counts_id is None:
                counts_id = int(meta["id"])
        return counts_id, design_id

    @app.get("/api/public-datasets", response_model=PublicDatasetCatalog, tags=["公开数据集"])
    def api_public_datasets() -> dict[str, Any]:
        catalog = omicsflow_gate.catalog(repo=repo, executable=executable)
        conn = _conn()
        try:
            items = []
            for item in catalog["items"]:
                enriched = dict(item)
                if item.get("placeholder"):
                    cid, did = _registered_ids(conn, str(item["id"]))
                    enriched["registered_counts_id"] = cid
                    enriched["registered_design_id"] = did
                enriched.setdefault("not_ready_reason", "")
                items.append(enriched)
        finally:
            conn.close()
        return {**catalog, "items": items}

    @app.post(
        "/api/public-datasets/{public_id}/register",
        response_model=PublicDatasetRegisterOut,
        tags=["公开数据集"],
    )
    def api_public_dataset_register(public_id: str) -> dict[str, Any]:
        catalog = omicsflow_gate.catalog(repo=repo, executable=executable)
        item = next((x for x in catalog["items"] if str(x.get("id")) == public_id), None)
        if item is None:
            raise HTTPException(status_code=404, detail=f"公开数据集不存在：{public_id}")
        if not item.get("placeholder"):
            raise HTTPException(
                status_code=400,
                detail=(
                    "OmicsFlow gate 真实数据集的自动登记尚未联调（未验证），暂只支持合成占位数据集"
                ),
            )
        counts_df, design_df = omicsflow_gate.build_placeholder_tables()
        batch = f"示例公开数据集：{public_id}"
        note = "合成占位数据；OmicsFlow gate 尚未就绪（未找到 gate_registry.json 或 gate 子命令）"
        conn = _conn()
        try:
            counts = datasets_ops.register_bytes(
                conn,
                data_dir,
                filename="placeholder_rna_counts.csv",
                data=counts_df.to_csv(index=False).encode("utf-8"),
                name="示例公开数据集（合成占位）：计数矩阵",
                description=(
                    "Control/Treat 各 3 个样本、24 个基因的合成 RNA-seq 计数矩阵；"
                    "OmicsFlow gate 尚未就绪，仅作界面与流程占位，"
                    "不是真实公开数据。"
                ),
                batch=batch,
                source="public_example",
                note=note,
            )
            design = datasets_ops.register_bytes(
                conn,
                data_dir,
                filename="placeholder_rna_design.csv",
                data=design_df.to_csv(index=False).encode("utf-8"),
                name="示例公开数据集（合成占位）：样本分组表",
                description="与合成计数矩阵配对的样本分组表（sample、group）。",
                batch=batch,
                source="public_example",
                note=note,
            )
        finally:
            conn.close()
        return {
            "public_id": public_id,
            "placeholder": True,
            "label": "合成占位（OmicsFlow gate 尚未就绪）",
            "dataset_id": int(counts["id"]),
            "design_dataset_id": int(design["id"]),
            "dataset_name": str(counts.get("name") or ""),
            "design_dataset_name": str(design.get("name") or ""),
            "message": f"已登记：{counts.get('name')}（合成占位，非真实公开数据）",
        }

    @app.get("/api/run-checks", response_model=RunCheckMap, tags=["分析"])
    def api_run_checks(limit: int = 200) -> dict[str, Any]:
        conn = _conn()
        try:
            checks = runs_repo.list_run_checks(conn)
            ordered = sorted(checks.items(), key=lambda item: item[0], reverse=True)[
                : max(1, min(limit, 1000))
            ]
        finally:
            conn.close()
        return {"checks": {str(run_id): _check_out(check) for run_id, check in ordered}}

    @app.post("/api/runs/{run_id}/crosscheck", response_model=RunCheckOut, tags=["分析"])
    def api_run_crosscheck(run_id: int) -> dict[str, Any]:
        conn = _conn()
        try:
            check = run_checks.check_run(
                conn, data_dir, int(run_id), crosscheck_root=crosscheck_root
            )
        except run_checks.CheckError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()
        return _check_out(check)
