# ruff: noqa: E501
"""OmicsFlow 模态运行公共执行器（Modalities 页与台账「分析这个」共用）。"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from provenio.adapters import gate_guard, omicsflow_modalities
from provenio.api import decision_ops, profile_ops, run_checks
from provenio.lineage import output_hashes
from provenio.registry import datasets as ds_repo
from provenio.registry import runs as runs_repo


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
            digest.update(f"{item.relative_to(path).as_posix()}:{stat.st_size}:{stat.st_mtime_ns}".encode())
    return digest.hexdigest()


def _hub_input(conn, hub_file_id: int) -> dict[str, Any]:
    scan = conn.execute("SELECT id FROM hub_scans ORDER BY id DESC LIMIT 1").fetchone()
    if scan is None:
        raise HTTPException(status_code=404, detail="台账尚未扫描")
    row = conn.execute(
        "SELECT id, rel_path, abs_path, name, category, sha256, hash_status FROM hub_files WHERE scan_id=? AND id=?",
        (int(scan["id"]), int(hub_file_id)),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="台账里找不到这个文件")
    return dict(row)


def execute_modality_run(
    conn,
    *,
    modality: str,
    input_path: str = "",
    out_dir: str = "",
    dataset_id: int | None = None,
    group_column: str = "",
    name: str = "",
    extra_args: list[str] | None = None,
    gate: dict[str, str] | None = None,
    hub_file_id: int | None = None,
    data_dir: str,
    crosscheck_root: str | None = None,
) -> dict[str, Any]:
    extra_args = list(extra_args or [])
    caller_args = list(extra_args)
    hub_record: dict[str, Any] | None = None
    parent_dir_input = False
    if hub_file_id is not None:
        hub_record = _hub_input(conn, hub_file_id)
        if not input_path.strip():
            input_path = hub_record["abs_path"]
            if modality in {"bulk_rnaseq", "amplicon", "metabolomics"} and Path(input_path).is_file():
                input_path = str(Path(input_path).parent)
                parent_dir_input = True
    gate_result: dict[str, Any] | None = None
    if gate is not None:
        try:
            gate_result = gate_guard.run_gate(
                mode=gate.get("mode") or "auto",
                config_path=gate.get("config_path") or "",
                project_dir=gate.get("project_dir") or "",
                table_path=gate.get("table_path") or "",
                group_column=gate.get("group_column") or "",
                out_dir=gate.get("out_dir") or "",
            )
        except gate_guard.GateError as exc:
            raise HTTPException(status_code=400, detail={"message": str(exc), "gate": None}) from exc
        if gate_result.get("status") == "failed":
            raise HTTPException(status_code=400, detail={"message": "数据门禁未通过，已停止分析", "gate": gate_result})
    if not input_path.strip():
        raise HTTPException(status_code=400, detail="输入不存在：未提供输入路径")
    input_p = Path(input_path).expanduser()
    if not input_p.exists():
        raise HTTPException(status_code=400, detail=f"输入不存在：{input_p}")
    out_p = (
        Path(out_dir).expanduser()
        if out_dir.strip()
        else Path(data_dir) / "omicsflow" / "runs" / f"{int(time.time())}_{uuid.uuid4().hex[:6]}_{modality}"
    )
    try:
        project = input_p.name if input_p.is_dir() else input_p.parent.name
        profile = profile_ops.resolve(data_dir, project)
    except profile_ops.ProfileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    extra_args = profile_ops.analysis_args(profile["values"], modality, caller_args)
    if not dataset_id:
        if hub_record is not None:
            ds_repo.create_dataset_shell(
                conn,
                f"台账数据：{hub_record['name']}",
                description=f"来自研究台账文件 #{hub_record['id']}（{hub_record['category']}）的 OmicsFlow {modality} 分析输入",
                source=f"hub:{hub_record['rel_path']}",
            )
        else:
            input_name = name.strip() or (input_p.name if input_p.is_dir() else input_p.parent.name) or modality
            ds_repo.create_dataset_shell(
                conn,
                f"模态输入：{input_name}",
                description=f"OmicsFlow {modality} 运行输入目录（未登记原始数据版本）",
                source=f"omicsflow:{modality}",
            )
        dataset_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    params_for_db: dict[str, Any] = {
        "modality": modality,
        "name": name,
        "group_column": group_column,
        "out_dir": str(out_p),
        "extra_args": extra_args,
        "profile_hash": profile["hash"],
        "profile_analysis": profile["values"]["analysis"],
        "environment": {"python": sys.version.split()[0], "platform": platform.platform()},
        "input_path": str(input_p),
    }
    if hub_record is not None:
        params_for_db["hub_file_id"] = int(hub_record["id"])
        params_for_db["hub_file_path"] = hub_record["rel_path"]
        params_for_db["hub_file_sha256"] = hub_record.get("sha256") or ""
    if gate_result is not None:
        params_for_db["gate"] = {
            "engine": gate_result.get("engine"),
            "status": gate_result.get("status"),
            "issue_count": gate_result.get("issue_count", 0),
        }
    input_sha = (None if parent_dir_input else (hub_record or {}).get("sha256")) or _fingerprint_dir(input_p)
    run_id = runs_repo.create_run(
        conn,
        dataset_id=int(dataset_id),
        dataset_version_id=None,
        recipe_id=f"omicsflow_{modality}",
        recipe_name=f"OmicsFlow · {modality}",
        recipe_version="",
        params=params_for_db,
        input_sha256=input_sha,
    )
    try:
        package = omicsflow_modalities.run_modality(
            modality,
            input_path=input_p,
            out_dir=out_p,
            group_column=group_column,
            name=name,
            extra_args=extra_args,
        )
    except omicsflow_modalities.ModalityError as exc:
        runs_repo.finish_run(conn, run_id, status="failed", error=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    package["figures"] = [
        {**fig, "url": f"/api/omicsflow/runs/{run_id}/figures/{index}"}
        for index, fig in enumerate(package.get("figures") or [])
    ]
    summary = [
        {"label": "模态", "value": modality},
        {"label": "图件数", "value": package.get("figure_count", 0)},
        {"label": "交付层级", "value": len(package.get("levels") or [])},
    ]
    if hub_record is not None:
        summary.append({"label": "输入", "value": f"台账 #{hub_record['id']} · {hub_record['name']}"})
    if gate_result is not None:
        summary.append({"label": "门禁", "value": f"{gate_result.get('engine')} · {gate_result.get('status')}"})
    tables = [
        {"name": lv["label"], "rows": lv.get("files", 0), "file": f"{lv.get('dir') or ''}"}
        for lv in package.get("levels") or []
    ]
    check = run_checks.check_modality_package(conn, data_dir, run_id, package, crosscheck_root=crosscheck_root)
    params_for_db["package_dir"] = str(out_p)
    params_for_db["outputs"] = output_hashes(out_p)  # 事后逐个核对，改过即标过期
    params_for_db["command"] = package.get("command")
    runs_repo.finish_run(
        conn,
        run_id,
        status="ok",
        methods=(
            f"OmicsFlow {modality}（{package.get('delivery_version') or '版本未标注'}）；Studio 只读交付清单，不改写结果。"
        ),
        summary=summary,
        tables=tables,
        figures=[
            {
                "title": fig.get("title"),
                "caption": fig.get("caption_zh"),
                "how_to_read": fig.get("how_to_read_zh"),
                "url": fig.get("url"),
                "kind": "omicsflow_manifest",
            }
            for fig in package["figures"]
        ],
        duration_ms=int(package.get("duration_ms") or 0),
    )
    conn.execute(
        "UPDATE analysis_runs SET params_json=? WHERE id=?",
        (json.dumps({**params_for_db, "gate": params_for_db.get("gate")}, ensure_ascii=False), run_id),
    )
    conn.commit()
    decision = decision_ops.auto_record_from_run(
        conn,
        run_id,
        recipe_name=f"OmicsFlow {modality}",
        params={
            "modality": modality,
            "group_column": group_column,
            "name": name,
            "gate": (gate_result or {}).get("engine", "未启用"),
            "hub_file_id": hub_file_id,
        },
        dataset_id=int(dataset_id),
        modality=modality,
        engine=package.get("delivery_version") or "",
    )
    runs_repo.add_audit(
        conn,
        "analysis_run",
        run_id,
        "modality_run",
        {"modality": modality, "figure_count": package.get("figure_count", 0), "hub_file_id": hub_file_id},
    )
    return {
        "run_id": run_id,
        "status": "ok",
        "dataset_id": int(dataset_id),
        "package": package,
        "gate": gate_result,
        "check": {"status": check.get("status"), "verified": check.get("verified"), "total": check.get("total")},
        "decision": decision,
        "hub_file_id": hub_file_id,
        "input_sha256": input_sha,
    }
