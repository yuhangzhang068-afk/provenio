"""目录类文件导入器：清单 CSV、分析导航 xlsx、说明 md 与状态审计 md。

所有导入卡片都标记 created_by=importer、confirmed_by_user=0，保留原始验收状态与 SHA。
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from provenio.registry.repository import upsert_card
from provenio.registry.scanner import ensure_project

IMPORTER = "importer"
DATE_SUFFIX_RE = re.compile(r"_(\d{8})$")
AUDIT_DATE_RE = re.compile(r"审计日期[:：]\s*(\d{4}-\d{2}-\d{2})")


def _relative(path_text: str | None, root: Path | None) -> str | None:
    if not path_text:
        return path_text
    if root is not None:
        try:
            return Path(path_text).resolve(strict=False).relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return path_text


def _first_h1(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return None


def _first_paragraph(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            if lines:
                break
            continue
        lines.append(stripped)
        if sum(len(x) for x in lines) > 280:
            break
    return " ".join(lines)[:300]


def _map_manifest_kind(artifact_type: str, category: str) -> str:
    text = f"{artifact_type} {category}".lower()
    if any(k in text for k in ("script", "脚本", "code", "代码")):
        return "script"
    if any(k in text for k in ("table", "表格", "表", "matrix", "矩阵")):
        return "table"
    if any(k in text for k in ("figure", "图件", "图片", "plot")):
        return "figure"
    if any(k in text for k in ("handoff", "交接")):
        return "handoff"
    if any(k in text for k in ("decision", "决策")):
        return "decision"
    if any(k in text for k in ("report", "报告", "ppt", "pdf")):
        return "report"
    return "result"


def _manifest_summary(row: dict[str, str], rel_path: str | None) -> str:
    parts = [
        f"类别: {row.get('category', '')}",
        f"类型: {row.get('artifact_type', '')}",
        f"验收状态: {row.get('acceptance_status', '')}",
        f"范围/版本: {row.get('scope_or_version', '')}",
        f"路径: {rel_path or ''}",
    ]
    if row.get("sha256"):
        parts.append(f"SHA-256: {row['sha256']}")
    if row.get("notes"):
        parts.append(f"备注: {row['notes']}")
    return "；".join(parts)


def import_manifest(
    conn,
    manifest_path: Path,
    project_name: str,
    root_path: Path | None = None,
) -> dict[str, int]:
    """导入 DELIVERABLE_MANIFEST.csv 的每一行；保留验收状态与 SHA。"""
    project_id = ensure_project(conn, project_name, str(root_path) if root_path else None)
    created = updated = skipped = 0
    with manifest_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for line_no, row in enumerate(reader, start=2):
            if not row or not any((v or "").strip() for v in row.values()):
                skipped += 1
                continue
            title = (row.get("deliverable") or "").strip() or f"manifest row {line_no}"
            rel_path = _relative(row.get("artifact_path"), root_path)
            extra: dict[str, Any] = {
                "manifest_file": manifest_path.name,
                "row_number": line_no,
                "acceptance_status": row.get("acceptance_status", ""),
                "sha256": row.get("sha256", ""),
                "freeze_date": row.get("freeze_date", ""),
                "category": row.get("category", ""),
                "artifact_type": row.get("artifact_type", ""),
                "scope_or_version": row.get("scope_or_version", ""),
                "exists": row.get("exists", ""),
                "size_bytes": row.get("size_bytes", ""),
                "notes": row.get("notes", ""),
                "artifact_path": rel_path or "",
            }
            source_ref = f"manifest:{manifest_path.name}:{line_no}"
            existed = conn.execute(
                "SELECT 1 FROM cards WHERE project_id=? AND source_ref=?",
                (project_id, source_ref),
            ).fetchone()
            upsert_card(
                conn,
                project_id,
                kind=_map_manifest_kind(
                    row.get("artifact_type", ""), row.get("category", "")
                ),
                title=title,
                summary=_manifest_summary(row, rel_path),
                body="\n".join(f"{k}: {v}" for k, v in row.items() if v),
                status="draft",
                created_by=IMPORTER,
                source_ref=source_ref,
                source_path=rel_path,
                confirmed_by_user=0,
                extra=extra,
            )
            if existed:
                updated += 1
            else:
                created += 1
    return {"created": created, "updated": updated, "skipped": skipped}


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _pick_title(headers: list[str], values: list[str], row_no: int) -> str:
    preferred = ("名单或结果", "数据集", "名称", "标题", "name", "title")
    for key in preferred:
        for header, value in zip(headers, values, strict=False):
            if key.lower() in header.lower() and value:
                return value
    for value in values:
        if value:
            return value
    return f"row {row_no}"


def import_xlsx(
    conn,
    xlsx_path: Path,
    project_name: str,
    kind: str = "report",
    root_path: Path | None = None,
) -> dict[str, int]:
    """把分析导航 xlsx 的每个工作表数据行导入为目录卡片。"""
    project_id = ensure_project(conn, project_name, str(root_path) if root_path else None)
    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    created = updated = skipped = 0
    rel_path = _relative(str(xlsx_path), root_path)
    try:
        for ws in wb.worksheets:
            rows_iter = ws.iter_rows(values_only=True)
            try:
                header_row = next(rows_iter)
            except StopIteration:
                continue
            headers = [_cell_text(c) for c in header_row]
            for row_no, raw_values in enumerate(rows_iter, start=2):
                values = [_cell_text(c) for c in raw_values]
                if not any(values):
                    skipped += 1
                    continue
                title = _pick_title(headers, values, row_no)
                row_dict = {
                    headers[i] or f"col{i + 1}": values[i]
                    for i in range(len(values))
                    if values[i]
                }
                summary = "；".join(f"{k}: {v}" for k, v in row_dict.items())[:500]
                source_ref = f"xlsx:{xlsx_path.name}:{ws.title}:{row_no}"
                existed = conn.execute(
                    "SELECT 1 FROM cards WHERE project_id=? AND source_ref=?",
                    (project_id, source_ref),
                ).fetchone()
                upsert_card(
                    conn,
                    project_id,
                    kind=kind,
                    title=title[:200],
                    summary=summary,
                    body="\n".join(f"{k}: {v}" for k, v in row_dict.items()),
                    status="draft",
                    created_by=IMPORTER,
                    source_ref=source_ref,
                    source_path=rel_path,
                    confirmed_by_user=0,
                    extra={
                        "xlsx_file": xlsx_path.name,
                        "sheet": ws.title,
                        "row_number": row_no,
                        "row_data": row_dict,
                    },
                )
                if existed:
                    updated += 1
                else:
                    created += 1
    finally:
        wb.close()
    return {"created": created, "updated": updated, "skipped": skipped}


def import_markdown_file(
    conn,
    md_path: Path,
    project_name: str,
    kind: str = "report",
    root_path: Path | None = None,
) -> int:
    """导入单个 Markdown 文档：标题取首个 H1，日期取文件名 _YYYYMMDD 后缀。"""
    project_id = ensure_project(conn, project_name, str(root_path) if root_path else None)
    text = md_path.read_text(encoding="utf-8", errors="replace")
    title = _first_h1(text) or md_path.stem
    match = DATE_SUFFIX_RE.search(md_path.stem)
    date = None
    if match:
        raw = match.group(1)
        date = f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    rel_path = _relative(str(md_path), root_path)
    return upsert_card(
        conn,
        project_id,
        kind=kind,
        title=title,
        summary=_first_paragraph(text),
        body=text,
        status="draft",
        created_by=IMPORTER,
        source_ref=f"md:{md_path.name}",
        source_path=rel_path,
        confirmed_by_user=0,
        extra={"filename": md_path.name, "date": date},
    )


def import_markdown_dir(
    conn,
    directory: Path,
    project_name: str,
    kind: str = "report",
    root_path: Path | None = None,
) -> dict[str, int]:
    created = updated = 0
    files = sorted(p for p in directory.glob("*.md") if p.is_file())
    project_id = ensure_project(conn, project_name, str(root_path) if root_path else None)
    for md_path in files:
        existed = conn.execute(
            "SELECT 1 FROM cards WHERE project_id=? AND source_ref=?",
            (project_id, f"md:{md_path.name}"),
        ).fetchone()
        import_markdown_file(conn, md_path, project_name, kind=kind, root_path=root_path)
        if existed:
            updated += 1
        else:
            created += 1
    return {"created": created, "updated": updated, "skipped": 0}


def import_audit(
    conn,
    audit_path: Path,
    project_name: str,
    root_path: Path | None = None,
) -> int:
    project_id = ensure_project(conn, project_name, str(root_path) if root_path else None)
    text = audit_path.read_text(encoding="utf-8", errors="replace")
    title = _first_h1(text) or audit_path.stem
    match = AUDIT_DATE_RE.search(text)
    date = match.group(1) if match else None
    rel_path = _relative(str(audit_path), root_path)
    return upsert_card(
        conn,
        project_id,
        kind="report",
        title=title,
        summary=_first_paragraph(text),
        body=text,
        status="draft",
        created_by=IMPORTER,
        source_ref=f"audit:{audit_path.name}",
        source_path=rel_path,
        confirmed_by_user=0,
        extra={"filename": audit_path.name, "audit_date": date},
    )


def import_workspace(conn, root_path: Path, project_name: str | None = None) -> dict[str, Any]:
    """导入 PRJ 工作区中授权的目录类文件；不读取 01_原始数据入口。"""
    root = Path(root_path).resolve()
    project_name = project_name or root.name
    result: dict[str, Any] = {
        "project": project_name,
        "manifest": {"created": 0, "updated": 0, "skipped": 0},
        "xlsx": {},
        "markdown": {"created": 0, "updated": 0, "skipped": 0},
        "audit": 0,
    }
    manifest = root / "DELIVERABLE_MANIFEST.csv"
    if manifest.is_file():
        result["manifest"] = import_manifest(conn, manifest, project_name, root_path=root)
    nav = root / "分析导航"
    for name, kind in (("01_总目录.xlsx", "report"), ("03_名单与分析流程总表.xlsx", "dataset")):
        path = nav / name
        if path.is_file():
            result["xlsx"][name] = import_xlsx(
                conn, path, project_name, kind=kind, root_path=root
            )
    docs_dir = root / "00_说明与清单"
    if docs_dir.is_dir():
        result["markdown"] = import_markdown_dir(
            conn, docs_dir, project_name, kind="report", root_path=root
        )
    audit = root / "MASTER_STATUS_AUDIT.md"
    if audit.is_file():
        result["audit"] = import_audit(conn, audit, project_name, root_path=root)
    return result
