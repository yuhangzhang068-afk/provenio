"""运行级 crosscheck：把分析运行摘要数字与结果表独立重算值做成 pack 核对。

职责：
- 从 `data/runs/<id>/tables/*.csv` 独立重算事实（行数、差异基因数、上下调数、样本数）；
- 与运行摘要（summary_json）和结果表元数据（tables_json 的 rows）逐条比对；
- 调用既有 agent-crosscheck 适配器（`crosscheck.run_verify`）给出 VERIFIED / REFUTED；
- 结果写入 `run_checks` 表，供「结果与报告」「图件」页面显示 crosscheck 徽标。

注意：任何一条 REFUTED/INVALID/INVALIDATED 判为 mismatch；crosscheck 不可用或
未配置时如实记录 unavailable，不伪装成通过。
"""

from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path
from typing import Any

import pandas as pd

from provenio.adapters import crosscheck
from provenio.registry import runs as runs_repo


class CheckError(RuntimeError):
    """运行核对自身错误。"""


BAD_VERDICTS = {"REFUTED", "INVALID", "INVALIDATED"}


def _write_normalized(rows: list[tuple[int, str, Any]], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["__row__", "A", "B"])
        for row_number, label, value in rows:
            writer.writerow([row_number, label, value])


def _parse_float(value: Any) -> float | None:
    try:
        text = str(value).strip().replace(",", "")
        match = re.search(r"-?\d+(?:\.\d+)?", text)
        return float(match.group(0)) if match else None
    except (TypeError, ValueError):
        return None


def _facts_from_run(run: dict[str, Any], data_dir: Path) -> list[dict[str, Any]]:
    """构造事实与主张列表；每条含 key、label、expected、actual、tolerance。"""
    claims: list[dict[str, Any]] = []
    tables = run.get("tables") or []
    frames: dict[str, pd.DataFrame] = {}
    for entry in tables:
        name = str(entry.get("name") or "")
        rel = str(entry.get("file") or "")
        path = data_dir / "runs" / str(int(run["id"])) / rel
        if not path.is_file():
            raise CheckError(f"结果表文件缺失：{rel}")
        frame = pd.read_csv(path)
        frames[name] = frame
        claims.append(
            {
                "key": f"rows:{name}",
                "label": f"结果表「{name}」行数",
                "expected": float(entry.get("rows") or 0),
                "actual": float(len(frame)),
                "tol": 0.0,
            }
        )

    params = run.get("params") or {}
    summary = run.get("summary") or []
    table_for_diff: pd.DataFrame | None = None
    if "differential_all" in frames:
        table_for_diff = frames["differential_all"]
    else:
        for frame in frames.values():
            cols = {str(c).lower() for c in frame.columns}
            if "padj" in cols and "log2foldchange" in cols:
                table_for_diff = frame
                break

    facts: dict[str, float] = {}
    if table_for_diff is not None:
        cols = {str(c).lower(): str(c) for c in table_for_diff.columns}
        padj_col = cols.get("padj")
        lfc_col = cols.get("log2foldchange")
        alpha = _parse_float(params.get("alpha")) or 0.1
        genes = float(len(table_for_diff))
        significant = 0.0
        up = 0.0
        down = 0.0
        if padj_col and lfc_col:
            padj = pd.to_numeric(table_for_diff[padj_col], errors="coerce")
            lfc = pd.to_numeric(table_for_diff[lfc_col], errors="coerce")
            sig_mask = padj.notna() & (padj < alpha)
            significant = float(int(sig_mask.sum()))
            up = float(int((sig_mask & (lfc > 0)).sum()))
            down = float(int((sig_mask & (lfc < 0)).sum()))
        sample_cols = params.get("sample_cols")
        sample_count = float(len(sample_cols)) if isinstance(sample_cols, list) else None
        facts = {
            "genes": genes,
            "significant": significant,
            "up": up,
            "down": down,
        }
        if sample_count is not None:
            facts["samples"] = sample_count
        for item in summary:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            value = item.get("value")
            if label == "基因数" and "genes" in facts:
                claims.append(
                    {
                        "key": "genes",
                        "label": f"摘要「{label}」",
                        "expected": _parse_float(value) or 0.0,
                        "actual": facts["genes"],
                        "tol": 0.0,
                    }
                )
            elif label == "样本数" and "samples" in facts:
                claims.append(
                    {
                        "key": "samples",
                        "label": f"摘要「{label}」",
                        "expected": _parse_float(value) or 0.0,
                        "actual": facts["samples"],
                        "tol": 0.0,
                    }
                )
            elif label.startswith("显著") and "significant" in facts:
                claims.append(
                    {
                        "key": "significant",
                        "label": f"摘要「{label}」",
                        "expected": _parse_float(value) or 0.0,
                        "actual": facts["significant"],
                        "tol": 0.0,
                    }
                )
            elif label.startswith("上调") and "up" in facts:
                parts = [p.strip() for p in str(value or "").split("/")]
                if len(parts) == 2:
                    up_expected = _parse_float(parts[0]) or 0.0
                    down_expected = _parse_float(parts[1]) or 0.0
                    claims.append(
                        {
                            "key": "up",
                            "label": "摘要「上调」",
                            "expected": up_expected,
                            "actual": facts["up"],
                            "tol": 0.0,
                        }
                    )
                    claims.append(
                        {
                            "key": "down",
                            "label": "摘要「下调」",
                            "expected": down_expected,
                            "actual": facts["down"],
                            "tol": 0.0,
                        }
                    )
    return claims


def _build_pack(claims: list[dict[str, Any]], pack_dir: Path) -> list[dict[str, Any]]:
    data_dir = pack_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[int, str, Any]] = []
    report_lines: list[str] = ["# 运行结果核对", ""]
    crosscheck_claims: list[dict[str, Any]] = []
    for index, claim in enumerate(claims, start=1):
        row_number = index + 1  # 第 1 行是表头
        value = claim["actual"]
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        rows.append((row_number, f"item_{index:03d}", value))
        # crosscheck 会从引文措辞推断方向/显著性等维度；这里用中性措辞，
        # 避免「下调」「显著」等标签被误判为方向或统计声明。
        report_lines.append(f"- 核对项 {index:03d} 的数值为 {claim['expected']:g}")
        crosscheck_claims.append(
            {
                "id": f"C{index:03d}",
                "kind": "csv_cell",
                "type": "numeric",
                "text": f"核对项 {index:03d} 的数值",
                "locator": f"report.md#L{len(report_lines)}",
                "params": {
                    "file": "data/t0001.csv",
                    "where": {"__row__": str(row_number)},
                    "column": "B",
                    "expected": float(claim["expected"]),
                    "tol": float(claim.get("tol") or 0.0),
                },
            }
        )
    _write_normalized(rows, data_dir / "t0001.csv")
    (pack_dir / "report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    payload = {"schema": "crosscheck.claims/0.1", "claims": crosscheck_claims}
    (pack_dir / "claims.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return crosscheck_claims


def check_run(
    conn,
    data_dir: str | Path,
    run_id: int,
    *,
    crosscheck_root: str | Path | None = None,
    python: str | None = None,
) -> dict[str, Any]:
    """对一次分析运行做 crosscheck 并落库；永远返回写入后的核对记录。"""
    data_path = Path(data_dir)
    run = runs_repo.get_run(conn, int(run_id))
    if run is None:
        raise CheckError(f"运行记录 {run_id} 不存在")
    if run.get("status") != "ok":
        return runs_repo.save_run_check(
            conn,
            int(run_id),
            status="unavailable",
            verified=0,
            total=0,
            detail={"message": f"运行状态为 {run.get('status')}，未核对"},
        )
    try:
        claims = _facts_from_run(run, data_path)
    except CheckError as exc:
        return runs_repo.save_run_check(
            conn,
            int(run_id),
            status="error",
            verified=0,
            total=0,
            detail={"message": str(exc), "claims": []},
        )
    except Exception as exc:  # noqa: BLE001 - 单次核对失败不拖垮运行
        return runs_repo.save_run_check(
            conn,
            int(run_id),
            status="error",
            verified=0,
            total=0,
            detail={"message": f"读取结果表失败：{type(exc).__name__}: {exc}", "claims": []},
        )
    if not claims:
        return runs_repo.save_run_check(
            conn,
            int(run_id),
            status="unverifiable",
            verified=0,
            total=0,
            detail={"message": "没有可核对的摘要数字或结果表", "claims": []},
        )
    stamp = f"{int(time.time() * 1000)}"
    pack_dir = data_path / "runs" / str(int(run_id)) / "crosscheck" / f"pack_{stamp}"
    out_path = pack_dir.parent / f"verify_{stamp}.json"
    _build_pack(claims, pack_dir)
    try:
        report = crosscheck.run_verify(
            pack_dir, out_path, crosscheck_root=crosscheck_root, python=python
        )
    except crosscheck.CrosscheckError as exc:
        return runs_repo.save_run_check(
            conn,
            int(run_id),
            status="unavailable",
            verified=0,
            total=len(claims),
            detail={"message": str(exc), "claims": []},
        )
    by_id = {str(item.get("id")): item for item in report.get("results") or []}
    detail_claims: list[dict[str, Any]] = []
    verified = 0
    mismatch = False
    for index, claim in enumerate(claims, start=1):
        result = by_id.get(f"C{index:03d}") or {}
        verdict = str(result.get("verdict") or "INVALID")
        evidence = result.get("evidence") or {}
        if verdict == "VERIFIED":
            verified += 1
        if verdict in BAD_VERDICTS:
            mismatch = True
        detail_claims.append(
            {
                "label": claim["label"],
                "expected": claim["expected"],
                "actual": evidence.get("actual", claim["actual"]),
                "verdict": verdict,
                "detail": str(result.get("detail") or ""),
            }
        )
    total = len(claims)
    if mismatch:
        status = "mismatch"
    elif verified == total:
        status = "verified"
    else:
        status = "unverifiable"
    saved = runs_repo.save_run_check(
        conn,
        int(run_id),
        status=status,
        verified=verified,
        total=total,
        detail={
            "message": "全部一致" if status == "verified" else "存在不一致或无法核对项",
            "claims": detail_claims,
            "summary": report.get("summary") or {},
            "pack_sha256": report.get("pack_sha256"),
        },
    )
    runs_repo.add_audit(
        conn,
        "analysis_run",
        int(run_id),
        "crosschecked",
        {"status": status, "verified": verified, "total": total},
    )
    return saved


__all__ = ["CheckError", "check_run"]


def check_modality_package(
    conn,
    data_dir: str | Path,
    run_id: int,
    package: dict[str, Any],
    *,
    crosscheck_root: str | Path | None = None,
    python: str | None = None,
) -> dict[str, Any]:
    """对 OmicsFlow 模态交付包做 crosscheck：图件 PNG 数、验证通过项、报告存在。"""
    figures = package.get("figures") or []
    checked_figures = [f for f in figures if f.get("png_exists")]
    validation = package.get("validation") or {}
    checks_list = validation.get("checks") if isinstance(validation, dict) else None
    total_checks = len(checks_list) if isinstance(checks_list, list) else 0
    passed_checks = (
        sum(1 for c in checks_list if str((c or {}).get("status") or "").upper() == "PASS")
        if isinstance(checks_list, list)
        else 0
    )
    claims = [
        {
            "label": "图件 manifest 条数与 PNG 实际存在数",
            "expected": float(len(figures)),
            "actual": float(len(checked_figures)),
            "tol": 0.0,
        },
        {
            "label": "validation_report 通过项数",
            "expected": float(total_checks),
            "actual": float(passed_checks) if total_checks else 0.0,
            "tol": 0.0,
        },
        {
            "label": "report.html 存在（1=是）",
            "expected": 1.0,
            "actual": 1.0 if package.get("report_path") else 0.0,
            "tol": 0.0,
        },
    ]
    work = Path(data_dir) / "runs" / str(int(run_id)) / "modality_check"
    pack = work / "pack"
    pack.mkdir(parents=True, exist_ok=True)
    claims_payload = []
    report_lines = ["# 模态交付核对", ""]
    rows = []
    for index, claim in enumerate(claims, start=1):
        row_number = index + 1
        value = claim["actual"]
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        rows.append((row_number, f"item_{index:03d}", value))
        report_lines.append(f"- 核对项 {index:03d} 的数值为 {claim['expected']:g}")
        claims_payload.append(
            {
                "id": f"C{index:03d}",
                "kind": "csv_cell",
                "type": "numeric",
                "text": f"核对项 {index:03d} 的数值",
                "locator": f"report.md#L{len(report_lines)}",
                "params": {
                    "file": "data/t0001.csv",
                    "where": {"__row__": str(row_number)},
                    "column": "B",
                    "expected": float(claim["expected"]),
                    "tol": 0.0,
                },
            }
        )
    _write_normalized(rows, pack / "data" / "t0001.csv")
    (pack / "report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    (pack / "claims.json").write_text(
        json.dumps(
            {"schema": "crosscheck.claims/0.1", "claims": claims_payload},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    try:
        report = crosscheck.run_verify(
            pack, work / "verify_report.json", crosscheck_root=crosscheck_root, python=python
        )
    except Exception as exc:  # noqa: BLE001
        return runs_repo.save_run_check(
            conn,
            int(run_id),
            status="unavailable",
            verified=0,
            total=len(claims),
            detail={"message": f"crosscheck 不可用或失败：{exc}", "claims": []},
        )
    by_id = {str(item.get("id")): item for item in report.get("results") or []}
    detail_claims = []
    verified = 0
    mismatch = False
    for index, claim in enumerate(claims, start=1):
        result = by_id.get(f"C{index:03d}") or {}
        verdict = str(result.get("verdict") or "INVALID")
        evidence = result.get("evidence") or {}
        if verdict == "VERIFIED":
            verified += 1
        if verdict in BAD_VERDICTS:
            mismatch = True
        detail_claims.append(
            {
                "label": claim["label"],
                "expected": claim["expected"],
                "actual": evidence.get("actual", claim["actual"]),
                "verdict": verdict,
                "detail": str(result.get("detail") or ""),
            }
        )
    total = len(claims)
    status = "mismatch" if mismatch else ("verified" if verified == total else "unverifiable")
    saved = runs_repo.save_run_check(
        conn,
        int(run_id),
        status=status,
        verified=verified,
        total=total,
        detail={
            "message": "模态交付包核对完成",
            "claims": detail_claims,
            "summary": report.get("summary") or {},
        },
    )
    runs_repo.add_audit(
        conn,
        "analysis_run",
        int(run_id),
        "crosschecked",
        {"status": status, "verified": verified, "total": total, "kind": "modality"},
    )
    return saved
