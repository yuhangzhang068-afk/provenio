# ruff: noqa: E501
"""台账浏览视图后端：原始数据视图、表格预览/统计/导出、图库原图、三合一搜索。"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from provenio.api import qa_ops

IMAGE_MEDIA = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
TABLE_EXTS = {".csv", ".tsv", ".xlsx", ".xls"}
DATA_LIKE = ("处理后", "表", "分析结果")


def _latest_scan_id(conn) -> int | None:
    row = conn.execute("SELECT id FROM hub_scans ORDER BY id DESC LIMIT 1").fetchone()
    return int(row["id"]) if row else None


def _hub_file(conn, file_id: int) -> dict[str, Any] | None:
    sid = _latest_scan_id(conn)
    if sid is None:
        return None
    row = conn.execute("SELECT * FROM hub_files WHERE scan_id = ? AND id = ?", (sid, int(file_id))).fetchone()
    return dict(row) if row else None


def raw_view(conn, *, limit: int = 300) -> dict[str, Any]:
    """原始数据视图：按项目/任务号分组，带校验和、位置、处理后版本、被哪些图件引用。"""
    sid = _latest_scan_id(conn)
    if sid is None:
        return {"groups": [], "total": 0}
    rows = conn.execute(
        "SELECT id, rel_path, abs_path, name, category, ext, size_bytes, mtime, sha256, hash_status, "
        "task_no, file_date, parent_dir FROM hub_files WHERE scan_id = ? AND category = '原始数据' "
        "ORDER BY task_no, rel_path LIMIT ?",
        (sid, max(1, min(int(limit), 1000))),
    ).fetchall()
    other = conn.execute(
        "SELECT id, name, rel_path, category, task_no FROM hub_files WHERE scan_id = ? AND category IN ('处理后', '表', '分析结果')",
        (sid,),
    ).fetchall()
    links = conn.execute(
        "SELECT data_file_id, figure_file_id, script_file_id FROM hub_links WHERE scan_id = ? AND data_file_id IS NOT NULL",
        (sid,),
    ).fetchall()
    names = {
        int(r["id"]): dict(r)
        for r in conn.execute("SELECT id, name, rel_path FROM hub_files WHERE scan_id = ?", (sid,)).fetchall()
    }
    links_by_data: dict[int, list[dict[str, Any]]] = {}
    for link in links:
        did = int(link["data_file_id"])
        links_by_data.setdefault(did, []).append(dict(link))
    runs = conn.execute("SELECT id, params_json, status, recipe_name FROM analysis_runs ORDER BY id DESC LIMIT 200").fetchall()
    used_by_runs: dict[int, list[dict[str, Any]]] = {}
    for run in runs:
        try:
            params = json.loads(run["params_json"] or "{}")
        except (ValueError, TypeError):
            continue
        hid = params.get("hub_file_id")
        if hid is not None:
            used_by_runs.setdefault(int(hid), []).append(
                {"run_id": int(run["id"]), "recipe_name": run["recipe_name"], "status": run["status"]}
            )
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = dict(row)
        task = item["task_no"] or ""
        project = item["parent_dir"].split("/")[0] if item["parent_dir"] else "(根目录)"
        processed = []
        for cand in other:
            c = dict(cand)
            if c["id"] == item["id"]:
                continue
            same_task = bool(task) and c["task_no"] == task
            same_stem = _stem(c["name"]) and _stem(c["name"]) == _stem(item["name"])
            if same_task or same_stem:
                processed.append({"id": int(c["id"]), "name": c["name"], "category": c["category"], "rel_path": c["rel_path"]})
        item["processed"] = processed[:12]
        item["used_by_figures"] = [
            {
                "link_id": int(link["figure_file_id"]),
                "figure_name": names.get(int(link["figure_file_id"]), {}).get("name", ""),
                "script_name": names.get(int(link["script_file_id"]), {}).get("name", "") if link.get("script_file_id") else "",
            }
            for link in links_by_data.get(int(item["id"]), [])
        ][:12]
        item["used_by_runs"] = used_by_runs.get(int(item["id"]), [])[:8]
        item.pop("abs_path", None)
        groups.setdefault(task or project, []).append(item)
    return {
        "groups": [{"group": key, "count": len(items), "files": items} for key, items in groups.items()],
        "total": len(rows),
    }


def _stem(name: str) -> str:
    stem = Path(name).stem.lower()
    stem = re.sub(r"20\d{2}[-_.]?\d{1,2}[-_.]?\d{1,2}", "", stem)
    stem = re.sub(r"(?i)n-\d+", "", stem)
    stem = re.sub(r"[\s_\-.()（）【】\[\]0-9]+", "", stem)
    return stem


def _clean(value: Any) -> Any:
    try:
        import pandas as pd

        if pd.isna(value):
            return ""
    except Exception:
        pass
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def table_data(conn, file_id: int, *, column: str = "", q: str = "", max_rows: int = 5000) -> tuple[dict[str, Any], Any]:
    """读取本地表格（只读）；返回 (预览与统计, 过滤后的 DataFrame)。"""
    target = _hub_file(conn, file_id)
    if target is None:
        raise FileNotFoundError("文件不在最新台账快照里")
    ext = target["ext"].lower()
    if ext not in TABLE_EXTS:
        raise ValueError(f"不支持的表格格式：{ext or '未知'}（支持 csv/tsv/xlsx/xls）")
    path = Path(target["abs_path"])
    if not path.is_file():
        raise FileNotFoundError("本机文件不存在或已移动")
    if int(target["size_bytes"] or 0) > 200 * 1024 * 1024:
        raise ValueError("表格超过 200 MB，请在本地用专业工具打开")
    import pandas as pd

    if ext in (".xlsx", ".xls"):
        frame = pd.read_excel(path, nrows=max_rows)
    else:
        sep = "\t" if ext == ".tsv" else ","
        frame = pd.read_csv(path, sep=sep, nrows=max_rows, low_memory=False)
    full_rows = len(frame)
    truncated = full_rows >= max_rows
    columns = [str(c) for c in frame.columns]
    stats: list[dict[str, Any]] = []
    for col in frame.columns:
        series = frame[col]
        numeric = pd.to_numeric(series, errors="coerce")
        has_numeric = bool(numeric.notna().any())
        stats.append(
            {
                "name": str(col),
                "non_null": int(series.notna().sum()),
                "unique": int(series.nunique(dropna=True)),
                "numeric": has_numeric,
                "min": round(float(numeric.min()), 4) if has_numeric and numeric.notna().any() else None,
                "max": round(float(numeric.max()), 4) if has_numeric and numeric.notna().any() else None,
                "mean": round(float(numeric.mean()), 4) if has_numeric and numeric.notna().any() else None,
            }
        )
    filtered = frame
    if column and column in columns and q.strip():
        mask = filtered[column].astype(str).str.contains(q.strip(), case=False, na=False, regex=False)
        filtered = filtered[mask]
    elif q.strip():
        mask = filtered.astype(str).apply(lambda col: col.str.contains(q.strip(), case=False, na=False, regex=False))
        filtered = filtered[mask.any(axis=1)]
    rows = [[str(_clean(v)) for v in rec] for rec in filtered.head(50).itertuples(index=False, name=None)]
    payload = {
        "file": {
            "id": int(target["id"]),
            "name": target["name"],
            "rel_path": target["rel_path"],
            "ext": ext,
            "task_no": target["task_no"],
            "file_date": target["file_date"],
            "size_bytes": int(target["size_bytes"]),
        },
        "columns": columns,
        "column_stats": stats,
        "rows": rows,
        "shown_rows": len(rows),
        "matched_rows": int(len(filtered)),
        "full_rows": full_rows,
        "truncated": truncated,
        "filter": {"column": column, "q": q},
    }
    return payload, filtered


def table_export_csv(conn, file_id: int, *, column: str = "", q: str = "") -> str:
    payload, filtered = table_data(conn, file_id, column=column, q=q)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(payload["columns"])
    for row in filtered.head(5000).itertuples(index=False, name=None):
        writer.writerow(["" if v is None else v for v in row])
    return buffer.getvalue()


def image_target(conn, file_id: int) -> tuple[Path, str] | None:
    target = _hub_file(conn, file_id)
    if target is None:
        return None
    ext = target["ext"].lower()
    if target["category"] != "图" and ext not in IMAGE_MEDIA:
        return None
    path = Path(target["abs_path"])
    if not path.is_file():
        return None
    return path, IMAGE_MEDIA.get(ext, "application/octet-stream")


def combined_search(conn, query: str, *, limit: int = 20) -> dict[str, Any]:
    """三合一搜索：文件名（台账元数据）＋全文（知识库词匹配）＋语义（本地向量）。"""
    q = query.strip()
    if not q:
        return {"query": q, "files": [], "fulltext": [], "semantic": []}
    sid = _latest_scan_id(conn)
    files: list[dict[str, Any]] = []
    if sid is not None:
        needle = f"%{q}%"
        files = [
            dict(r)
            for r in conn.execute(
                "SELECT id, rel_path, name, category, ext, size_bytes, mtime, task_no, file_date, hash_status "
                "FROM hub_files WHERE scan_id = ? AND (name LIKE ? OR rel_path LIKE ? OR task_no LIKE ?) ORDER BY rel_path LIMIT ?",
                (sid, needle, needle, needle, max(1, min(int(limit), 100))),
            ).fetchall()
        ]
    like = f"%{q}%"
    fulltext_rows = conn.execute(
        "SELECT id, title, kind, source_path, location, body FROM knowledge_entries "
        "WHERE title LIKE ? OR body LIKE ? OR tags LIKE ? ORDER BY updated_at DESC LIMIT ?",
        (like, like, like, max(1, min(int(limit), 100))),
    ).fetchall()
    fulltext = []
    for row in fulltext_rows:
        body = row["body"] or ""
        idx = body.lower().find(q.lower())
        snippet = body[max(0, idx - 30) : idx + 120] if idx >= 0 else body[:120]
        fulltext.append(
            {
                "entry_id": int(row["id"]),
                "title": row["title"],
                "kind": row["kind"],
                "source_path": row["source_path"],
                "location": row["location"] or ("正文" if idx < 0 else f"字符 {idx + 1}"),
                "snippet": snippet,
            }
        )
    semantic = qa_ops.retrieve(conn, q, k=limit)
    return {"query": q, "files": files, "fulltext": fulltext, "semantic": semantic}
