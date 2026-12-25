"""D3 一键核对与审计包导出：刷新过期 → crosscheck → 报告/声明/返修清单 → zip。

所有内容来自档案库与本机文件，不读取未登记路径，也不修改原稿或结果表。
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from provenio.adapters.crosscheck import CrosscheckError
from provenio.api import numbers_ops
from provenio.api.review_reports import (
    data_availability,
    review_report_markdown,
    revision_checklist_markdown,
)
from provenio.registry import numbers as repo

PACKAGE_SCHEMA = "provenio.audit_package/0.1"
def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _display(path: str | None, tables_dir: str) -> str | None:
    if not path:
        return None
    try:
        return Path(path).relative_to(Path(tables_dir)).as_posix()
    except ValueError:
        return Path(path).name


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _claim_payload(claim: dict[str, Any], tables_dir: str) -> dict[str, Any]:
    files = []
    for item in claim.get("files", []):
        files.append(
            {
                "role": item["role"],
                "path": _display(item["path"], tables_dir) or "",
                "sha256": item["sha256"],
                "exists": item["exists"],
                "changed": item["changed"],
            }
        )
    return {
        "claim_id": int(claim["id"]),
        "ordinal": int(claim["ordinal"]),
        "line": int(claim["line"]),
        "value_text": claim["value_text"],
        "unit": claim.get("unit"),
        "kind": claim.get("kind"),
        "context": claim.get("context") or "",
        "line_text": claim.get("line_text") or "",
        "status": claim["status"],
        "match_status": claim["match_status"],
        "candidate_total": int(claim.get("candidate_total") or 0),
        "source_path": claim.get("source_path"),
        "source_sheet": claim.get("source_sheet"),
        "source_cell": claim.get("source_cell"),
        "source_value": claim.get("source_value"),
        "script_path": claim.get("script_path"),
        "input_paths": [
            _display(item, tables_dir) or item for item in (claim.get("input_paths") or [])
        ],
        "confirmed_at": claim.get("confirmed_at"),
        "stale_reason": claim.get("stale_reason"),
        "crosscheck_verdict": claim.get("crosscheck_verdict"),
        "crosscheck_detail": claim.get("crosscheck_detail"),
        "files": files,
    }


def build_findings(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """从数字主张生成返修清单：required（必改）在前，warning（提示）在后。"""
    findings: list[dict[str, Any]] = []
    for claim in claims:
        base = {
            "claim_id": claim["claim_id"],
            "line": claim["line"],
            "value_text": claim["value_text"],
            "unit": claim.get("unit"),
            "context": claim["context"],
            "status": claim["status"],
            "crosscheck_verdict": claim.get("crosscheck_verdict"),
            "source_path": claim.get("source_path"),
            "source_cell": claim.get("source_cell"),
        }
        if claim["status"] == "unbound":
            if claim["match_status"] == "no_source":
                findings.append(
                    {
                        **base,
                        "category": "no_source",
                        "severity": "required",
                        "reason": "结果表目录中没有找到与该数字匹配的候选单元格",
                        "action": "补充结果表/输入数据并重新登记，或核对稿件表述",
                    }
                )
            elif claim["match_status"] == "ambiguous":
                findings.append(
                    {
                        **base,
                        "category": "ambiguous",
                        "severity": "required",
                        "reason": f"存在 {claim['candidate_total']} 个候选单元格，尚未人工确认",
                        "action": "人工选择来源单元格并确认绑定",
                    }
                )
            else:
                findings.append(
                    {
                        **base,
                        "category": "unbound",
                        "severity": "required",
                        "reason": "已有候选单元格，尚未确认绑定",
                        "action": "人工确认来源单元格",
                    }
                )
        if claim["status"] == "stale":
            findings.append(
                {
                    **base,
                    "category": "stale",
                    "severity": "required",
                    "reason": claim.get("stale_reason") or "来源文件指纹已变化",
                    "action": "重跑分析或更新来源文件后重新确认绑定",
                }
            )
        verdict = claim.get("crosscheck_verdict")
        if verdict == "REFUTED":
            findings.append(
                {
                    **base,
                    "category": "mismatch",
                    "severity": "required",
                    "reason": claim.get("crosscheck_detail")
                    or "crosscheck 判定稿件数字与来源单元格不一致",
                    "action": "修改稿件数字或修正结果表后重新核对",
                }
            )
        elif verdict and verdict != "VERIFIED":
            findings.append(
                {
                    **base,
                    "category": "review",
                    "severity": "warning",
                    "reason": f"crosscheck 判定 {verdict}"
                    + (f"：{claim['crosscheck_detail']}" if claim.get("crosscheck_detail") else ""),
                    "action": "人工复核该数字与来源单元格",
                }
            )
        elif claim["status"] == "confirmed" and not verdict:
            findings.append(
                {
                    **base,
                    "category": "unchecked",
                    "severity": "warning",
                    "reason": "crosscheck 尚未给出判定",
                    "action": "运行 crosscheck 或人工复核",
                }
            )
    findings.sort(
        key=lambda item: (
            0 if item["severity"] == "required" else 1,
            item["line"],
            item["claim_id"],
        )
    )
    return findings


def run_review(
    conn,
    manuscript_id: int,
    *,
    work_dir: str | Path,
    crosscheck_root: str | Path | None = None,
    python: str | None = None,
) -> dict[str, Any]:
    """一键核对：刷新过期、调用 crosscheck、写出报告/声明/清单/清单哈希并打包 zip。"""
    manuscript = repo.get_manuscript(conn, manuscript_id)
    if manuscript is None:
        raise ValueError(f"稿件 {manuscript_id} 不存在")
    path = Path(str(manuscript["path"]))
    if not path.is_file():
        raise ValueError(f"稿件文件已不存在：{manuscript['path']}")
    repo.refresh_staleness(conn, manuscript_id=manuscript_id)

    crosscheck: dict[str, Any] = {"status": "skipped", "checked": 0, "message": ""}
    bound = [
        claim
        for claim in repo.manuscript_claims(conn, manuscript_id)
        if claim["status"] in ("confirmed", "stale")
        and claim.get("source_path")
        and claim.get("source_cell")
    ]
    if not bound:
        crosscheck["message"] = "没有已确认绑定的数字，未调用 crosscheck"
    else:
        try:
            result = numbers_ops.run_crosscheck(
                conn,
                manuscript_id,
                work_dir=work_dir,
                crosscheck_root=crosscheck_root,
                python=python,
            )
            crosscheck = {
                "status": "completed",
                "checked": result["checked"],
                "summary": result["summary"],
                "pack_sha256": result.get("pack_sha256"),
                "message": f"已核对 {result['checked']} 条已确认数字",
            }
        except (ValueError, CrosscheckError) as exc:
            crosscheck = {"status": "unavailable", "checked": 0, "message": str(exc)}

    repo.refresh_staleness(conn, manuscript_id=manuscript_id)
    detail = numbers_ops.manuscript_detail(conn, manuscript_id)
    if detail is None:
        raise ValueError(f"稿件 {manuscript_id} 不存在")
    tables_dir = str(detail["tables_dir"])
    claims = []
    for base in detail["claims"]:
        full = repo.get_claim(conn, int(base["id"])) or base
        merged = {**base, "files": full.get("files", [])}
        claims.append(_claim_payload(merged, tables_dir))
    findings = build_findings(claims)
    generated_at = _now()
    counts = detail["counts"]
    payload: dict[str, Any] = {
        "schema": PACKAGE_SCHEMA,
        "manuscript_id": int(detail["id"]),
        "title": detail["title"],
        "path": detail["path"],
        "format": detail["format"],
        "manuscript_sha256": detail["sha256"],
        "tables_dir": tables_dir,
        "generated_at": generated_at,
        "counts": counts,
        "crosscheck": crosscheck,
        "required_count": sum(1 for item in findings if item["severity"] == "required"),
        "warning_count": sum(1 for item in findings if item["severity"] == "warning"),
        "findings": findings,
        "claims": claims,
        "data_availability": data_availability(
            title=detail["title"],
            manuscript_sha256=detail["sha256"],
            counts=counts,
            claims=claims,
            findings=findings,
            crosscheck=crosscheck,
            generated_at=generated_at,
        ),
    }
    checklist = revision_checklist_markdown(
        title=detail["title"], findings=findings, generated_at=generated_at
    )
    report_md = review_report_markdown(payload=payload, claims=claims, findings=findings)

    reviews_dir = Path(work_dir) / "reviews"
    package_dir = reviews_dir / f"manuscript_{manuscript_id}"
    package_dir.mkdir(parents=True, exist_ok=True)
    files_to_write = {
        "review_report.md": report_md.encode("utf-8"),
        "review_report.json": (
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8"),
        "data_availability.md": payload["data_availability"].encode("utf-8"),
        "revision_checklist.md": checklist.encode("utf-8"),
    }
    for name, data in files_to_write.items():
        (package_dir / name).write_bytes(data)
    manifest_files = {
        name: _sha256_bytes(data) for name, data in sorted(files_to_write.items())
    }
    manifest = {
        "schema": PACKAGE_SCHEMA,
        "generated_at": generated_at,
        "manuscript_id": int(manuscript_id),
        "files": manifest_files,
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    (package_dir / "manifest.json").write_bytes(manifest_bytes)

    zip_path = reviews_dir / f"manuscript_{manuscript_id}_audit_package.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in [*sorted(files_to_write), "manifest.json"]:
            archive.write(package_dir / name, arcname=name)
    files = [
        {
            "path": path_.name,
            "size": len(path_.read_bytes()),
            "sha256": _sha256_bytes(path_.read_bytes()),
        }
        for path_ in sorted(package_dir.iterdir())
        if path_.is_file()
    ]
    return {
        **payload,
        "claims": claims,
        "files": files,
        "package_dir": str(package_dir),
        "zip_path": str(zip_path),
        "download_url": f"/api/manuscripts/{manuscript_id}/audit-package",
    }


def audit_package_path(work_dir: str | Path, manuscript_id: int) -> Path:
    return Path(work_dir) / "reviews" / f"manuscript_{manuscript_id}_audit_package.zip"
