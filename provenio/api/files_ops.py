"""文件区分类（S3-W12）：把工作区真实文件分成脚本/数据/图表/报告/临时。

只读取 `data_dir` 与档案库里的真实记录，不伪造条目，不返回本机绝对路径；
「全部」= 五类合并。脚本文件可预览文本；报告未导出站点时如实标「站点未导出」。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from provenio.registry import reports as reports_repo

CATEGORY_LABELS = {
    "script": "脚本",
    "data": "数据",
    "figure": "图表",
    "report": "报告",
    "temp": "临时",
}
TEXT_SUFFIXES = {".py", ".yaml", ".yml", ".md", ".txt", ".json", ".html", ".csv", ".tsv"}


def _mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return ""


def _size(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _item(
    *,
    category: str,
    rel_path: str,
    name: str,
    detail: str,
    size_bytes: int,
    modified_at: str,
    link: str = "",
    exists: bool = True,
    preview: bool = False,
    sort_key: str = "",
) -> dict[str, Any]:
    return {
        "id": f"{category}:{rel_path}",
        "category": category,
        "category_label": CATEGORY_LABELS[category],
        "name": name,
        "detail": detail,
        "rel_path": rel_path,
        "size_bytes": int(size_bytes),
        "modified_at": modified_at,
        "link": link,
        "exists": bool(exists),
        "preview": bool(preview),
        "_sort": sort_key or modified_at,
    }


def _recipe_name(path: Path) -> str:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(payload, dict):
            return str(payload.get("name") or path.stem)
    except (OSError, yaml.YAMLError):
        pass
    return path.stem


def _script_items(base: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    recipes_dir = base / "recipes"
    if not recipes_dir.is_dir():
        return items
    for path in sorted(recipes_dir.glob("*.yaml")):
        rel = path.relative_to(base).as_posix()
        items.append(
            _item(
                category="script",
                rel_path=rel,
                name=path.name,
                detail=f"自定义模块配方：{_recipe_name(path)}",
                size_bytes=_size(path),
                modified_at=_mtime(path),
                preview=True,
            )
        )
    scripts_dir = recipes_dir / "scripts"
    if scripts_dir.is_dir():
        for path in sorted(scripts_dir.glob("*.py")):
            rel = path.relative_to(base).as_posix()
            items.append(
                _item(
                    category="script",
                    rel_path=rel,
                    name=path.name,
                    detail="「我的脚本变模块」脚本文件",
                    size_bytes=_size(path),
                    modified_at=_mtime(path),
                    preview=True,
                )
            )
    return items


def _data_items(conn, base: Path) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT v.id, v.dataset_id, v.version_no, v.filename, v.stored_path, v.size_bytes,"
        " v.sha256, v.rows, v.cols, d.name FROM dataset_versions v"
        " JOIN datasets d ON d.id = v.dataset_id ORDER BY v.id DESC"
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        path = Path(str(row["stored_path"]))
        if not path.is_absolute():
            path = base / path
        try:
            rel = path.resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            rel = f"uploads/{row['filename']}"
        exists = path.is_file()
        items.append(
            _item(
                category="data",
                rel_path=rel,
                name=f"{row['name']} v{row['version_no']} · {row['filename']}",
                detail=(
                    f"{row['rows']} 行 × {row['cols']} 列 · sha256 "
                    f"{str(row['sha256'])[:12]}…"
                ),
                size_bytes=_size(path) if exists else int(row["size_bytes"] or 0),
                modified_at=_mtime(path) if exists else "",
                link=f"/data?id={int(row['dataset_id'])}",
                exists=exists,
            )
        )
    return items


def _figure_items(base: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    runs_dir = base / "runs"
    if not runs_dir.is_dir():
        return items
    for run_dir in sorted(runs_dir.iterdir()):
        if not run_dir.is_dir() or not run_dir.name.isdigit():
            continue
        figures_dir = run_dir / "figures"
        if not figures_dir.is_dir():
            continue
        for path in sorted(figures_dir.iterdir()):
            if not path.is_file():
                continue
            rel = path.relative_to(base).as_posix()
            items.append(
                _item(
                    category="figure",
                    rel_path=rel,
                    name=path.name,
                    detail=(
                        f"运行 #{run_dir.name} 生成的图件"
                        f"（{path.suffix.lstrip('.') or 'file'}）"
                    ),
                    size_bytes=_size(path),
                    modified_at=_mtime(path),
                    link=f"/api/runs/{run_dir.name}/files/{rel.split('/', 2)[-1]}",
                )
            )
    return items


def _report_items(conn, base: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for report in reports_repo.list_reports(conn, 200):
        report_id = int(report["id"])
        index = base / "sites" / f"report_{report_id}" / "index.html"
        exists = index.is_file()
        rel = index.relative_to(base).as_posix() if exists else f"sites/report_{report_id}"
        items.append(
            _item(
                category="report",
                rel_path=rel,
                name=f"报告 #{report_id}：{report['title']}",
                detail=(
                    f"老师站点 index.html · 运行 "
                    f"{'、'.join(f'#{x}' for x in report.get('run_ids') or [])}"
                    if exists
                    else "报告在档案库中，站点尚未导出"
                ),
                size_bytes=_size(index) if exists else 0,
                modified_at=_mtime(index) if exists else str(report.get("created_at") or ""),
                link=f"/results?report={report_id}",
                exists=True,
                sort_key=str(report.get("created_at") or ""),
            )
        )
    return items


def _temp_items(base: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    runs_dir = base / "runs"
    if not runs_dir.is_dir():
        return items
    for run_dir in sorted(runs_dir.iterdir()):
        if not run_dir.is_dir() or not run_dir.name.isdigit():
            continue
        for path in sorted(run_dir.rglob("*")):
            if not path.is_file():
                continue
            rel_in_run = path.relative_to(run_dir).as_posix()
            is_temp = (
                rel_in_run.startswith("_inputs/")
                or rel_in_run.endswith(".log")
                or rel_in_run.startswith("crosscheck/")
                or rel_in_run in ("params.json", "result.json", "run_info.json", "engine.json")
            )
            if not is_temp:
                continue
            rel = path.relative_to(base).as_posix()
            items.append(
                _item(
                    category="temp",
                    rel_path=rel,
                    name=path.name,
                    detail=f"运行 #{run_dir.name} 的临时文件（输入副本/日志/核对包/中间配置）",
                    size_bytes=_size(path),
                    modified_at=_mtime(path),
                    link=f"/api/runs/{run_dir.name}/files/{rel_in_run}",
                )
            )
    return items


def list_files(
    conn, data_dir: str | Path, category: str = "all"
) -> dict[str, Any]:
    base = Path(data_dir)
    if category not in ("all", *CATEGORY_LABELS):
        raise ValueError(f"未知文件分类：{category}")
    groups: dict[str, list[dict[str, Any]]] = {
        "script": _script_items(base),
        "data": _data_items(conn, base),
        "figure": _figure_items(base),
        "report": _report_items(conn, base),
        "temp": _temp_items(base),
    }
    counts = {key: len(value) for key, value in groups.items()}
    counts["all"] = sum(counts.values())
    if category == "all":
        items = [item for group in groups.values() for item in group]
        items.sort(key=lambda item: (item["_sort"], item["name"]), reverse=True)
    else:
        items = sorted(
            groups[category], key=lambda item: (item["_sort"], item["name"]), reverse=True
        )
    for item in items:
        item.pop("_sort", None)
    return {"category": category, "counts": counts, "count": len(items), "items": items}


def read_text_file(data_dir: str | Path, rel_path: str, max_bytes: int = 200_000) -> dict[str, Any]:
    base = Path(data_dir).resolve()
    candidate = (base / rel_path).resolve()
    if not candidate.is_relative_to(base) or not candidate.is_file():
        raise ValueError("文件不存在或路径不合法")
    if candidate.suffix.lower() not in TEXT_SUFFIXES:
        raise ValueError("这个文件不是可预览的文本文件")
    raw = candidate.read_bytes()
    truncated = len(raw) > max_bytes
    text = raw[:max_bytes].decode("utf-8", errors="replace")
    return {"path": rel_path, "text": text, "truncated": truncated}


__all__ = ["CATEGORY_LABELS", "list_files", "read_text_file"]
