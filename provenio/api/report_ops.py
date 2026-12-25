# ruff: noqa: E501
"""结果对比、中文报告、复现包与老师站点（PW-W4）。"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import mistune

from provenio.api import analysis_ops
from provenio.registry import datasets as ds_repo
from provenio.registry import reports as repo
from provenio.registry import runs as runs_repo


class ReportError(Exception):
    """报告与站点操作失败的统一错误。"""


SHARE_KEYS = ("metrics", "tables", "methods", "figures", "data")


def normalize_share(raw: dict[str, Any] | None) -> dict[str, bool]:
    raw = raw or {}
    return {key: bool(raw.get(key, key != "data")) for key in SHARE_KEYS}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_runs(conn, run_ids: list[int]) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for run_id in run_ids:
        run = runs_repo.get_run(conn, int(run_id))
        if run is None:
            raise ReportError(f"运行 #{run_id} 不存在")
        if run["status"] != "ok":
            raise ReportError(f"运行 #{run_id} 状态为 {run['status']}，不能写入报告")
        runs.append(run)
    if not runs:
        raise ReportError("至少选择一次分析运行")
    return runs


def _fmt_value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def build_document(conn, data_dir: str | Path, runs: list[dict[str, Any]], share: dict[str, bool]):
    """把运行记录整理成结构化报告（Markdown 与站点共用同一份数据）。"""
    first = runs[0]
    dataset = ds_repo.get_dataset(conn, first["dataset_id"])
    version = ds_repo.get_version(conn, first["dataset_id"], first.get("dataset_version_id"))
    meta: dict[str, Any] = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "dataset_name": first.get("dataset_name") or (dataset or {}).get("name", ""),
        "dataset": dataset,
        "version": version,
    }
    sections: list[dict[str, Any]] = []
    for index, run in enumerate(runs, start=1):
        figures: list[dict[str, Any]] = []
        if share["figures"]:
            for fig in run.get("figures") or []:
                rel = fig.get("files", {}).get("svg") or fig.get("file") or ""
                if not rel:
                    continue
                src = Path(data_dir) / "runs" / str(run["id"]) / rel
                if not src.is_file():
                    continue
                target_rel = f"figures/fig_{run['id']}_{Path(rel).name}"
                figures.append(
                    {
                        "title": fig.get("title") or fig.get("name") or Path(rel).stem,
                        "name": fig.get("name") or Path(rel).stem,
                        "source": src,
                        "rel": target_rel,
                        "run_id": run["id"],
                    }
                )
        tables: list[dict[str, Any]] = []
        if share["tables"]:
            for table in run.get("tables") or []:
                name = str(table.get("name") or "")
                if not name:
                    continue
                try:
                    preview = analysis_ops.table_preview(conn, data_dir, run["id"], name, limit=20)
                except analysis_ops.AnalysisError:
                    continue
                tables.append(
                    {
                        "name": name,
                        "rows": table.get("rows"),
                        "cols": table.get("cols"),
                        "columns": preview.get("columns", []),
                        "rows_preview": preview.get("rows", []),
                    }
                )
        sections.append(
            {
                "index": index,
                "run_id": run["id"],
                "recipe_name": run["recipe_name"],
                "dataset_name": run.get("dataset_name") or "",
                "version_no": run.get("version_no"),
                "created_at": run["created_at"],
                "duration_ms": run.get("duration_ms", 0),
                "params": run.get("params") or {},
                "input_sha256": run.get("input_sha256") or "",
                "metrics": (run.get("summary") or []) if share["metrics"] else [],
                "tables": tables,
                "figures": figures,
                "methods": (run.get("methods") or "") if share["methods"] else "",
                "warnings": run.get("warnings") or [],
            }
        )
    return {"meta": meta, "share": share, "sections": sections}


def render_markdown(title: str, doc: dict[str, Any]) -> str:
    meta = doc["meta"]
    version = meta.get("version") or {}
    lines = [f"# {title}", ""]
    lines.append(
        f"- 生成时间：{meta['generated_at']}"
        f"\n- 数据：{meta['dataset_name']}"
        + (
            f" v{version.get('version_no')}（{version.get('rows')} 行 × {version.get('cols')} 列）"
            if version
            else ""
        )
    )
    lines.append("")
    lines.append("## 结果与分析")
    lines.append("")
    for sec in doc["sections"]:
        lines.append(f"### {sec['index']}. {sec['recipe_name']}（运行 #{sec['run_id']}）")
        lines.append("")
        lines.append(
            f"数据：{sec['dataset_name']} v{sec['version_no']}；运行时间：{sec['created_at']}。"
        )
        lines.append("")
        if sec["metrics"]:
            lines.append("| 指标 | 数值 |")
            lines.append("| --- | --- |")
            for item in sec["metrics"]:
                lines.append(f"| {item.get('label', '')} | {item.get('value', '')} |")
            lines.append("")
        if sec["methods"]:
            lines.append(sec["methods"])
            lines.append("")
        for table in sec["tables"]:
            lines.append(
                f"**{table['name']}**（{table['rows']} 行 × {table['cols']} 列，前 20 行预览）"
            )
            lines.append("")
            cols = table["columns"]
            if cols:
                lines.append("| " + " | ".join(str(c) for c in cols) + " |")
                lines.append("| " + " | ".join("---" for _ in cols) + " |")
                for row in table["rows_preview"]:
                    lines.append("| " + " | ".join(_fmt_value(v) for v in row) + " |")
                lines.append("")
        for fig in sec["figures"]:
            lines.append(f"![{fig['title']}]({fig['rel']})")
            lines.append("")
        for warning in sec["warnings"]:
            lines.append(f"> 注意：{warning}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_markdown_html(markdown_text: str) -> str:
    """报告 Markdown → 安全预览 HTML。

    使用 mistune（BSD-3-Clause）并开启 escape=True：原始 HTML 一律转义，
    javascript: 等危险链接由 mistune 替换为无害占位，再交给前端预览。
    """
    renderer = mistune.create_markdown(escape=True, plugins=["table"])
    return str(renderer(markdown_text or ""))


def create_report(
    conn, data_dir: str | Path, *, title: str, run_ids: list[int], share: dict[str, Any] | None
) -> dict[str, Any]:
    clean_title = (title or "").strip() or "分析报告"
    runs = _load_runs(conn, run_ids)
    cfg = normalize_share(share)
    doc = build_document(conn, data_dir, runs, cfg)
    md = render_markdown(clean_title, doc)
    created = repo.create_report(
        conn,
        title=clean_title,
        dataset_id=runs[0]["dataset_id"],
        run_ids=list(run_ids),
        share=cfg,
        content_md=md,
    )
    runs_repo.add_audit(
        conn,
        "report",
        created["id"],
        "created",
        {"run_ids": list(run_ids), "share": cfg, "title": clean_title},
    )
    return created


def regenerate_report(
    conn, data_dir: str | Path, report_id: int, fields: dict[str, Any]
) -> dict[str, Any]:
    existing = repo.get_report(conn, report_id)
    if existing is None:
        raise ReportError(f"报告 #{report_id} 不存在")
    title = str(fields.get("title", existing["title"])).strip() or existing["title"]
    run_ids = list(fields.get("run_ids", existing["run_ids"]))
    share = normalize_share(fields.get("share", existing["share"]))
    runs = _load_runs(conn, run_ids)
    doc = build_document(conn, data_dir, runs, share)
    md = render_markdown(title, doc)
    updated = repo.update_report(
        conn,
        report_id,
        {
            "title": title,
            "run_ids": run_ids,
            "share": share,
            "content_md": md,
            "dataset_id": runs[0]["dataset_id"],
        },
    )
    return updated or existing


def compare_runs(conn, data_dir: str | Path, run_ids: list[int]) -> dict[str, Any]:
    runs = _load_runs(conn, run_ids)
    items = [
        {
            "id": run["id"],
            "recipe_id": run["recipe_id"],
            "recipe_name": run["recipe_name"],
            "dataset_name": run.get("dataset_name") or "",
            "created_at": run["created_at"],
            "duration_ms": run["duration_ms"],
            "params": run.get("params") or {},
        }
        for run in runs
    ]
    param_keys: list[str] = []
    for run in runs:
        for key in run.get("params") or {}:
            if key not in param_keys:
                param_keys.append(key)
    param_rows = []
    for key in param_keys:
        values = [(run.get("params") or {}).get(key) for run in runs]
        if len({json.dumps(v, ensure_ascii=False, sort_keys=True) for v in values}) > 1:
            param_rows.append({"key": key, "values": values})
    metric_labels: list[str] = []
    for run in runs:
        for item in run.get("summary") or []:
            label = str(item.get("label", ""))
            if label and label not in metric_labels:
                metric_labels.append(label)
    metric_rows = []
    for label in metric_labels:
        values = []
        for run in runs:
            found = next(
                (
                    i.get("value")
                    for i in (run.get("summary") or [])
                    if str(i.get("label")) == label
                ),
                None,
            )
            values.append(found)
        metric_rows.append({"label": label, "values": values})
    table_names: list[str] = []
    for run in runs:
        for table in run.get("tables") or []:
            name = str(table.get("name") or "")
            if name and name not in table_names:
                table_names.append(name)
    table_rows = []
    for name in table_names:
        shapes = []
        for run in runs:
            hit = next((t for t in (run.get("tables") or []) if t.get("name") == name), None)
            shapes.append(f"{hit.get('rows')}×{hit.get('cols')}" if hit else None)
        table_rows.append({"name": name, "shapes": shapes})
    methods = [run.get("methods") or "" for run in runs]
    return {
        "items": items,
        "same_recipe": len({run["recipe_id"] for run in runs}) == 1,
        "param_rows": param_rows,
        "metric_rows": metric_rows,
        "table_rows": table_rows,
        "methods_differ": len(set(methods)) > 1,
    }


SITE_CSS = """
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;max-width:920px;margin:0 auto;padding:28px 20px 80px;line-height:1.75;color:#1d2433;background:#fbfbfd}
h1{font-size:26px;margin:0 0 6px}h2{font-size:20px;margin:28px 0 8px;border-bottom:1px solid #e3e6ee;padding-bottom:6px}
h3{font-size:17px;margin:22px 0 6px}.meta{color:#5b6478;font-size:14px}
table{border-collapse:collapse;margin:10px 0;font-size:13px}th,td{border:1px solid #d8dce6;padding:5px 9px;text-align:left}
th{background:#eef1f7}figure{margin:16px 0}figure img{max-width:100%;background:#fff;border:1px solid #e3e6ee;border-radius:6px;padding:8px}
figcaption{font-size:13px;color:#5b6478}.methods{background:#f2f4f9;border-left:3px solid #4a7c59;padding:10px 14px;border-radius:4px;font-size:14px}
.annot{margin-top:40px;border-top:2px solid #c9cfdb;padding-top:16px}textarea{width:100%;min-height:120px;font:inherit;padding:8px;border:1px solid #c9cfdb;border-radius:6px}
button{font:inherit;padding:6px 14px;border-radius:6px;border:1px solid #4a7c59;background:#4a7c59;color:#fff;cursor:pointer}.hint{font-size:13px;color:#5b6478}
"""

ANNOTATION_SCRIPT = """
function exportAnnotations(){
  var anchor=document.getElementById('anchor').value.trim();
  var text=document.getElementById('note').value.trim();
  var author=document.getElementById('author').value.trim();
  if(!text){alert('请先填写批注内容');return;}
  var existing=JSON.parse(document.getElementById('existing').value||'[]');
  existing.push({anchor:anchor,text:text,author:author});
  document.getElementById('existing').value=JSON.stringify(existing);
  var blob=new Blob([JSON.stringify({annotations:existing},null,2)],{type:'application/json'});
  var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='annotations.json';a.click();
  var ul=document.getElementById('annot-list');
  ul.innerHTML=existing.map(function(x){return '<li>'+((x.anchor||'全文')+'：'+x.text+(x.author?'（'+x.author+'）':''))+'</li>';}).join('');
  document.getElementById('note').value='';
}
"""


def _html_table(table: dict[str, Any]) -> str:
    cols = table.get("columns") or []
    if not cols:
        return ""
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in cols)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(_fmt_value(v))}</td>" for v in row) + "</tr>"
        for row in table.get("rows_preview") or []
    )
    return (
        f"<p><strong>{html.escape(table['name'])}</strong>"
        f"（{table['rows']} 行 × {table['cols']} 列，前 20 行预览）</p>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    )


def render_site_html(
    report: dict[str, Any], doc: dict[str, Any], annotations: list[dict[str, Any]]
) -> str:
    meta = doc["meta"]
    version = meta.get("version") or {}
    parts: list[str] = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        f"<title>{html.escape(report['title'])}</title><style>{SITE_CSS}</style></head><body>",
        f"<h1>{html.escape(report['title'])}</h1>",
        f'<div class="meta">生成时间：{html.escape(meta["generated_at"])} · 数据：'
        f"{html.escape(meta['dataset_name'])}"
        + (
            f" v{version.get('version_no')}（{version.get('rows')} 行 × {version.get('cols')} 列）"
            if version
            else ""
        )
        + "</div>",
        "<h2>结果与分析</h2>",
    ]
    for sec in doc["sections"]:
        parts.append(
            f"<h3>{sec['index']}. {html.escape(sec['recipe_name'])}（运行 #{sec['run_id']}）</h3>"
        )
        parts.append(
            f'<div class="meta">数据：{html.escape(sec["dataset_name"])} v{sec["version_no"]} · '
            f"运行时间：{html.escape(str(sec['created_at']))}</div>"
        )
        if sec["metrics"]:
            rows = "".join(
                f"<tr><td>{html.escape(str(i.get('label', '')))}</td>"
                f"<td>{html.escape(str(i.get('value', '')))}</td></tr>"
                for i in sec["metrics"]
            )
            parts.append(
                f"<table><thead><tr><th>指标</th><th>数值</th></tr></thead><tbody>{rows}</tbody></table>"
            )
        if sec["methods"]:
            parts.append(f'<div class="methods">{html.escape(sec["methods"])}</div>')
        for table in sec["tables"]:
            parts.append(_html_table(table))
        for fig in sec["figures"]:
            parts.append(
                f'<figure><img src="{html.escape(fig["rel"])}" alt="{html.escape(fig["title"])}">'
                f"<figcaption>{html.escape(fig['title'])}</figcaption></figure>"
            )
        for warning in sec["warnings"]:
            parts.append(f'<p class="hint">注意：{html.escape(str(warning))}</p>')
    existing_json = json.dumps(
        [
            {
                "anchor": a.get("anchor", ""),
                "text": a.get("text", ""),
                "author": a.get("author", ""),
            }
            for a in annotations
        ],
        ensure_ascii=False,
    ).replace("</", "<\\/")
    items = "".join(
        f"<li>{html.escape((a.get('anchor') or '全文') + '：' + a.get('text', '') + (f'（{a.get("author")}）' if a.get('author') else ''))}</li>"
        for a in annotations
    )
    parts.append(
        '<div class="annot"><h2>批注</h2>'
        '<p class="hint">在这里写批注，点「导出批注 JSON」得到 annotations.json，回到 Studio「结果与报告」页导入。</p>'
        '<p class="field"><label>位置（如 结果表 group_tests / 图件 / 方法段）：'
        '<input type="text" id="anchor" placeholder="全文"></label> '
        '<label>署名：<input type="text" id="author" placeholder="老师姓名"></label></p>'
        '<textarea id="note" placeholder="批注内容"></textarea>'
        '<p><button type="button" onclick="exportAnnotations()">导出批注 JSON</button></p>'
        '<input type="hidden" id="existing" value="'
        + html.escape(existing_json, quote=True)
        + '"><ul id="annot-list">'
        + items
        + "</ul></div>"
    )
    parts.append(f"<script>{ANNOTATION_SCRIPT}</script></body></html>")
    return "\n".join(parts)


def _crate_metadata(title: str, files: list[tuple[str, Path]]) -> dict[str, Any]:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    has_part = []
    for rel, path in files:
        has_part.append(
            {
                "@id": rel,
                "@type": "File",
                "name": Path(rel).name,
                "contentSize": path.stat().st_size,
                "sha256": _sha256_file(path),
            }
        )
    return {
        "@context": "https://w3id.org/ro/crate/1.1/context",
        "@graph": [
            {
                "@id": "ro-crate-metadata.json",
                "@type": "CreativeWork",
                "about": {"@id": "./"},
                "conformsTo": {"@id": "https://w3id.org/ro/crate/1.1"},
                "description": f"Provenio 复现包：{title}",
            },
            {
                "@id": "./",
                "@type": "Dataset",
                "name": title,
                "datePublished": now,
                "hasPart": has_part,
            },
        ],
    }


def _write_checksums(directory: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    lines: list[str] = []
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = path.relative_to(directory).as_posix()
        if rel == "checksums.sha256":
            continue
        digest = _sha256_file(path)
        size = path.stat().st_size
        entries.append({"path": rel, "bytes": size, "sha256": digest})
        lines.append(f"{digest}  {rel}")
    (directory / "checksums.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entries


def export_site(conn, data_dir: str | Path, report_id: int) -> dict[str, Any]:
    report = repo.get_report(conn, report_id)
    if report is None:
        raise ReportError(f"报告 #{report_id} 不存在")
    runs = _load_runs(conn, report["run_ids"])
    share = normalize_share(report["share"])
    doc = build_document(conn, data_dir, runs, share)
    site_dir = Path(data_dir) / "sites" / f"report_{int(report_id)}"
    if site_dir.exists():
        shutil.rmtree(site_dir)
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "figures").mkdir(exist_ok=True)
    for sec in doc["sections"]:
        for fig in sec["figures"]:
            shutil.copy2(fig["source"], site_dir / fig["rel"])
    if share["data"]:
        version = doc["meta"].get("version") or {}
        version_file = ds_repo.get_stored_path(conn, int(version["id"])) if version else None
        if version_file and Path(version_file).is_file():
            (site_dir / "data").mkdir(exist_ok=True)
            src = Path(version_file)
            shutil.copy2(src, site_dir / "data" / src.name)
    annotations = repo.list_annotations(conn, report_id)
    (site_dir / "index.html").write_text(
        render_site_html(report, doc, annotations), encoding="utf-8"
    )
    (site_dir / "report.md").write_text(report["content_md"], encoding="utf-8")
    files_for_crate = [
        (p.relative_to(site_dir).as_posix(), p) for p in site_dir.rglob("*") if p.is_file()
    ]
    crate = _crate_metadata(report["title"], files_for_crate)
    (site_dir / "ro-crate-metadata.json").write_text(
        json.dumps(crate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    entries = _write_checksums(site_dir)
    runs_repo.add_audit(conn, "report", report_id, "site_exported", {"files": len(entries)})
    return {"report_id": report_id, "dir": str(site_dir), "files": entries}


def site_file(data_dir: str | Path, report_id: int, rel_path: str = "index.html") -> Path:
    base = (Path(data_dir) / "sites" / f"report_{int(report_id)}").resolve()
    candidate = (base / rel_path).resolve()
    if not candidate.is_relative_to(base):
        raise ReportError("站点文件路径不合法")
    if not candidate.is_file():
        raise ReportError("站点尚未生成或文件不存在")
    return candidate


def crate_zip(conn, data_dir: str | Path, report_id: int) -> tuple[bytes, str]:
    report = repo.get_report(conn, report_id)
    if report is None:
        raise ReportError(f"报告 #{report_id} 不存在")
    site = export_site(conn, data_dir, report_id)
    base = Path(site["dir"])
    buffer = io.BytesIO()
    safe_title = re.sub(r"[\\/:*?\"<>|\s]+", "_", report["title"]).strip("_") or "report"
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            archive.write(path, f"{safe_title}/{path.relative_to(base).as_posix()}")
    return buffer.getvalue(), f"{safe_title}_复现包.zip"


def import_annotations(conn, report_id: int, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    report = repo.get_report(conn, report_id)
    if report is None:
        raise ReportError(f"报告 #{report_id} 不存在")
    if not items:
        raise ReportError("批注内容为空")
    existing = {(a["anchor"], a["text"]) for a in repo.list_annotations(conn, report_id)}
    added = 0
    for item in items:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        anchor = str(item.get("anchor") or "").strip()
        if (anchor, text) in existing:
            continue
        existing.add((anchor, text))
        repo.add_annotation(
            conn, report_id, anchor=anchor, text=text, author=str(item.get("author") or "").strip()
        )
        added += 1
    runs_repo.add_audit(conn, "report", report_id, "annotations_imported", {"added": added})
    return repo.list_annotations(conn, report_id)
