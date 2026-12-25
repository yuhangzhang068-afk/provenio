# ruff: noqa: E501
"""个人研究数据台账：扫描结果入库、关联、问题发现、最新版与来龙去脉查询。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from provenio.api.researchhub_scan import DEFAULT_HASH_LIMIT_BYTES, scan_tree

CATEGORIES = ["原始数据", "处理后", "表", "分析结果", "图", "稿件", "脚本", "文献", "笔记与问答", "其他"]
DATA_CATEGORIES = ("原始数据", "处理后", "表", "分析结果")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _stem_key(name: str) -> str:
    stem = Path(name).stem.lower()
    stem = re.sub(r"20\d{2}[-_.]?\d{1,2}[-_.]?\d{1,2}", "", stem)
    stem = re.sub(r"(?i)n-\d+", "", stem)
    stem = re.sub(r"(?i)(v\d+|版本?\d+|初稿|终稿|最终|final|copy|副本|修订|修改|草稿|定稿)", "", stem)
    stem = re.sub(r"[\s_\-.()（）【】\[\]0-9]+", "", stem)
    return stem


def _chapter_for(figure_rel: str) -> str:
    low = figure_rel.lower()
    rules = [
        ("方法", ("方法", "method", "流程", "设计", "protocol")),
        ("讨论", ("讨论", "discussion", "机制")),
        ("补充材料", ("补充", "supp", "/s1", "/s2", "/s3")),
        ("结果", ("结果", "result", "箱线", "柱状", "散点", "曲线", "热图", "趋势", "行为", "体重", "血糖")),
    ]
    for chapter, words in rules:
        if any(word in low for word in words):
            return chapter
    return "待确认"


def _pick_latest(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not items:
        return None
    return max(items, key=lambda item: (item.get("file_date") or "", item.get("mtime") or 0.0))


def _build_links(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    key_by_id = {item["id"]: _stem_key(item["name"]) for item in files}

    def _buckets(candidates: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for cand in candidates:
            other = key_by_id.get(cand["id"], "")
            if len(other) >= 2:
                buckets.setdefault(other[:2], []).append(cand)
        return buckets

    def _match(
        figure: dict[str, Any],
        candidates: list[dict[str, Any]],
        buckets: dict[str, list[dict[str, Any]]],
    ) -> tuple[list[dict[str, Any]], str]:
        task = figure.get("task_no") or ""
        if task:
            pool = [c for c in candidates if c["id"] != figure["id"] and c.get("task_no") == task]
            if pool:
                return pool, f"按任务号 {task} 自动匹配"
        key = key_by_id.get(figure["id"], "")
        if len(key) >= 2:
            pool = []
            for cand in buckets.get(key[:2], []):
                if cand["id"] == figure["id"]:
                    continue
                other = key_by_id.get(cand["id"], "")
                if len(other) >= 2 and (other == key or other.startswith(key) or key.startswith(other)):
                    pool.append(cand)
            if pool:
                return pool, "按文件名自动匹配（待确认）"
        return [], ""

    data_candidates = [f for f in files if f["category"] in DATA_CATEGORIES]
    script_candidates = [f for f in files if f["category"] == "脚本"]
    manuscript_candidates = [f for f in files if f["category"] == "稿件"]
    data_buckets = _buckets(data_candidates)
    script_buckets = _buckets(script_candidates)
    manuscript_buckets = _buckets(manuscript_candidates)

    links: list[dict[str, Any]] = []
    for figure in (f for f in files if f["category"] == "图"):
        data_pool, data_note = _match(figure, data_candidates, data_buckets)
        script_pool, script_note = _match(figure, script_candidates, script_buckets)
        ms_pool, ms_note = _match(figure, manuscript_candidates, manuscript_buckets)
        data = _pick_latest(data_pool)
        script = _pick_latest(script_pool)
        manuscript = _pick_latest(ms_pool)
        if not (data or script or manuscript):
            continue
        chapter = _chapter_for(figure["rel_path"])
        strong = bool(figure.get("task_no")) and (data or script or manuscript)
        confidence = 0.9 if strong else 0.5
        note_parts = [part for part in (data_note, script_note, ms_note) if part]
        status = "auto" if chapter != "待确认" and strong else "pending"
        links.append(
            {
                "figure_file_id": figure["id"],
                "data_file_id": data["id"] if data else None,
                "script_file_id": script["id"] if script else None,
                "manuscript_file_id": manuscript["id"] if manuscript else None,
                "chapter": chapter,
                "confidence": confidence,
                "status": status,
                "note": "；".join(dict.fromkeys(note_parts)) or "自动匹配",
            }
        )
    return links


def _days_later(later: float, earlier: float) -> str:
    return f"{(later - earlier) / 86400:.1f} 天"


def _build_findings(
    files: list[dict[str, Any]], links: list[dict[str, Any]], created_at: str
) -> list[dict[str, Any]]:
    by_id = {item["id"]: item for item in files}
    findings: list[dict[str, Any]] = []

    def add(kind: str, severity: str, title: str, detail: str, ids: list[int], task_no: str = "") -> None:
        findings.append(
            {
                "kind": kind,
                "severity": severity,
                "title": title,
                "detail": detail,
                "task_no": task_no,
                "file_ids_json": json.dumps(sorted(set(ids))),
                "created_at": created_at,
            }
        )

    # 1) 内容完全相同的重复文件
    by_hash: dict[str, list[dict[str, Any]]] = {}
    for item in files:
        if item.get("hash_status") == "hashed" and item.get("sha256") and item["size_bytes"] > 0:
            by_hash.setdefault(item["sha256"], []).append(item)
    for group in by_hash.values():
        if len(group) < 2:
            continue
        names = "、".join(item["rel_path"] for item in group[:4])
        add(
            "duplicate",
            "medium",
            f"重复文件 ×{len(group)}：{group[0]['name']}",
            f"内容 SHA-256 相同：{names}" + (" 等" if len(group) > 4 else ""),
            [item["id"] for item in group],
            group[0].get("task_no") or "",
        )

    # 2) 孤儿文件（图件无来源 / 稿件无图件 / 数据或脚本未被任何图件引用）
    referenced = {
        key: {link[key] for link in links if link.get(key)}
        for key in ("figure_file_id", "data_file_id", "script_file_id", "manuscript_file_id")
    }
    for item in files:
        if item["category"] == "图" and item["id"] not in referenced["figure_file_id"]:
            add(
                "orphan_file",
                "low",
                f"孤儿图件：{item['name']}",
                f"未匹配到任何数据、脚本或稿件：{item['rel_path']}",
                [item["id"]],
                item.get("task_no") or "",
            )
        elif item["category"] == "稿件" and item["id"] not in referenced["manuscript_file_id"]:
            add(
                "orphan_file",
                "low",
                f"稿件无对应图件：{item['name']}",
                f"未匹配到同任务号/同名的图件：{item['rel_path']}",
                [item["id"]],
                item.get("task_no") or "",
            )
        elif item["category"] in (*DATA_CATEGORIES, "脚本"):
            key = "script_file_id" if item["category"] == "脚本" else "data_file_id"
            if item["id"] not in referenced[key]:
                add(
                    "orphan_file",
                    "low",
                    f"未被引用的{item['category']}文件：{item['name']}",
                    f"没有图件匹配到它：{item['rel_path']}",
                    [item["id"]],
                    item.get("task_no") or "",
                )

    # 3) 数据/分析更新后可能过期的图件与论文数字
    stale_numbers: set[tuple[int, int]] = set()
    for link in links:
        figure = by_id.get(link["figure_file_id"])
        if figure is None:
            continue
        sources = [
            by_id[link[key]]
            for key in ("data_file_id", "script_file_id")
            if link.get(key) and link[key] in by_id
        ]
        newer_sources = [src for src in sources if src["mtime"] > figure["mtime"] + 60]
        if newer_sources:
            latest_src = max(newer_sources, key=lambda item: item["mtime"])
            add(
                "stale_figure",
                "high",
                f"可能过期的图件：{figure['name']}",
                f"{latest_src['category']}「{latest_src['name']}」比图件晚 "
                f"{_days_later(latest_src['mtime'], figure['mtime'])}：{figure['rel_path']}",
                [figure["id"], latest_src["id"]],
                figure.get("task_no") or "",
            )
        manuscript = by_id.get(link.get("manuscript_file_id") or -1)
        if manuscript is not None:
            newer_than_ms = [src for src in sources if src["mtime"] > manuscript["mtime"] + 60]
            if newer_than_ms:
                src = max(newer_than_ms, key=lambda item: item["mtime"])
                marker = (manuscript["id"], src["id"])
                if marker not in stale_numbers:
                    stale_numbers.add(marker)
                    add(
                        "stale_numbers",
                        "high",
                        f"论文数字可能过期：{manuscript['name']}",
                        f"{src['category']}「{src['name']}」比稿件版本晚 "
                        f"{_days_later(src['mtime'], manuscript['mtime'])}，相关图件：{figure['name']}",
                        [manuscript["id"], figure["id"], src["id"]],
                        manuscript.get("task_no") or "",
                    )

    # 4) 稿件版本冲突
    by_key: dict[str, list[dict[str, Any]]] = {}
    for item in (f for f in files if f["category"] == "稿件"):
        key = item.get("task_no") or _stem_key(item["name"])
        if key:
            by_key.setdefault(key, []).append(item)
    for group in by_key.values():
        if len(group) < 2:
            continue
        latest = _pick_latest(group)
        assert latest is not None
        others = [item["name"] for item in group if item["id"] != latest["id"]]
        add(
            "version_conflict",
            "medium",
            f"稿件版本冲突 ×{len(group)}：{latest.get('task_no') or latest['name']}",
            f"候选最新：{latest['name']}；其余版本：{'、'.join(others[:5])}"
            + (" 等" if len(others) > 5 else ""),
            [item["id"] for item in group],
            latest.get("task_no") or "",
        )
    return findings


def scan_and_store(
    conn,
    root: str | Path,
    *,
    hash_limit_bytes: int = DEFAULT_HASH_LIMIT_BYTES,
) -> dict[str, Any]:
    """执行只读扫描并把结果写入本机 registry.db（替换上一次台账快照）。"""
    started_at = _now()
    result = scan_tree(root, hash_limit_bytes=hash_limit_bytes)
    finished_at = _now()
    files = result["files"]
    stats = result["stats"]
    cursor = conn.execute(
        "INSERT INTO hub_scans (root_path, started_at, finished_at, duration_ms, files_total, "
        "total_bytes, hashed, skipped_large, skipped_other, skipped_dirs, skipped_symlinks, "
        "hash_limit_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            result["root_path"],
            started_at,
            finished_at,
            result["duration_ms"],
            stats["files_total"],
            stats["total_bytes"],
            stats["hashed"],
            stats["skipped_large"],
            stats["skipped_other"],
            stats["skipped_dirs"],
            stats["skipped_symlinks"],
            hash_limit_bytes,
        ),
    )
    scan_id = int(cursor.lastrowid)
    conn.executemany(
        "INSERT INTO hub_files (scan_id, rel_path, abs_path, name, category, ext, size_bytes, "
        "mtime, sha256, hash_status, task_no, file_date, parent_dir) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                scan_id,
                item["rel_path"],
                item["abs_path"],
                item["name"],
                item["category"],
                item["ext"],
                item["size_bytes"],
                item["mtime"],
                item["sha256"],
                item["hash_status"],
                item["task_no"],
                item["file_date"],
                item["parent_dir"],
            )
            for item in files
        ],
    )
    rows = conn.execute(
        "SELECT id, rel_path FROM hub_files WHERE scan_id = ?", (scan_id,)
    ).fetchall()
    id_by_rel = {row["rel_path"]: int(row["id"]) for row in rows}
    files_with_ids = [{**item, "id": id_by_rel[item["rel_path"]]} for item in files]
    links = _build_links(files_with_ids)
    findings = _build_findings(files_with_ids, links, finished_at)
    conn.executemany(
        "INSERT INTO hub_links (scan_id, figure_file_id, data_file_id, script_file_id, "
        "manuscript_file_id, chapter, confidence, status, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                scan_id,
                link["figure_file_id"],
                link["data_file_id"],
                link["script_file_id"],
                link["manuscript_file_id"],
                link["chapter"],
                link["confidence"],
                link["status"],
                link["note"],
                finished_at,
            )
            for link in links
        ],
    )
    conn.executemany(
        "INSERT INTO hub_findings (scan_id, kind, severity, title, detail, task_no, file_ids_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                scan_id,
                item["kind"],
                item["severity"],
                item["title"],
                item["detail"],
                item["task_no"],
                item["file_ids_json"],
                item["created_at"],
            )
            for item in findings
        ],
    )
    conn.execute("DELETE FROM hub_scans WHERE id != ?", (scan_id,))
    conn.commit()
    counts: dict[str, int] = {}
    for item in findings:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return {
        "scan_id": scan_id,
        "root_path": result["root_path"],
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": result["duration_ms"],
        "hash_limit_bytes": hash_limit_bytes,
        "stats": stats,
        "files_by_category": {
            cat: sum(1 for item in files if item["category"] == cat) for cat in CATEGORIES
        },
        "links": len(links),
        "links_pending": sum(1 for link in links if link["status"] == "pending"),
        "links_auto": sum(1 for link in links if link["status"] == "auto"),
        "findings": len(findings),
        "findings_by_kind": counts,
    }


def latest_scan(conn) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM hub_scans ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def _scan_id(conn, scan_id: int | None) -> int | None:
    if scan_id is not None:
        return int(scan_id)
    scan = latest_scan(conn)
    return int(scan["id"]) if scan else None


def overview(conn) -> dict[str, Any]:
    scan = latest_scan(conn)
    if scan is None:
        return {"schema": "provenio.hub/1", "scan": None, "categories": [], "findings": [], "links": {}}
    sid = int(scan["id"])
    categories = [
        {
            "category": row["category"],
            "count": int(row["count"]),
            "size_bytes": int(row["size_bytes"] or 0),
        }
        for row in conn.execute(
            "SELECT category, COUNT(*) AS count, SUM(size_bytes) AS size_bytes FROM hub_files "
            "WHERE scan_id = ? GROUP BY category",
            (sid,),
        ).fetchall()
    ]
    order = {cat: idx for idx, cat in enumerate(CATEGORIES)}
    categories.sort(key=lambda item: order.get(item["category"], 99))
    finding_rows = [
        dict(row)
        for row in conn.execute(
            "SELECT id, kind, severity, title, detail, task_no, file_ids_json, verified, created_at "
            "FROM hub_findings WHERE scan_id = ? ORDER BY CASE severity WHEN 'high' THEN 0 "
            "WHEN 'medium' THEN 1 ELSE 2 END, id LIMIT 24",
            (sid,),
        ).fetchall()
    ]
    counts = {
        row["kind"]: int(row["count"])
        for row in conn.execute(
            "SELECT kind, COUNT(*) AS count FROM hub_findings WHERE scan_id = ? GROUP BY kind", (sid,)
        ).fetchall()
    }
    link_stats = conn.execute(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN status='confirmed' THEN 1 ELSE 0 END) AS confirmed, "
        "SUM(CASE WHEN status='auto' THEN 1 ELSE 0 END) AS auto, "
        "SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) AS pending FROM hub_links WHERE scan_id = ?",
        (sid,),
    ).fetchone()
    return {
        "schema": "provenio.hub/1",
        "scan": scan,
        "categories": categories,
        "findings_counts": counts,
        "findings": finding_rows,
        "links": {
            "total": int(link_stats["total"] or 0),
            "confirmed": int(link_stats["confirmed"] or 0),
            "auto": int(link_stats["auto"] or 0),
            "pending": int(link_stats["pending"] or 0),
        },
    }


def _clean_dir(raw: str) -> str:
    return raw.strip().strip("/")


def list_files(
    conn,
    *,
    category: str = "",
    q: str = "",
    dir_path: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    sid = _scan_id(conn, None)
    if sid is None:
        return {"count": 0, "total": 0, "items": []}
    clauses = ["scan_id = ?"]
    params: list[Any] = [sid]
    if category:
        clauses.append("category = ?")
        params.append(category)
    if q:
        clauses.append("(rel_path LIKE ? OR task_no LIKE ? OR name LIKE ?)")
        needle = f"%{q.strip()}%"
        params.extend([needle, needle, needle])
    if dir_path:
        clauses.append("(parent_dir = ? OR parent_dir LIKE ?)")
        cleaned = _clean_dir(dir_path)
        params.extend([cleaned, f"{cleaned}/%"])
    where = " AND ".join(clauses)
    total = int(conn.execute(f"SELECT COUNT(*) FROM hub_files WHERE {where}", params).fetchone()[0])
    rows = conn.execute(
        "SELECT id, rel_path, name, category, ext, size_bytes, mtime, sha256, hash_status, "
        f"task_no, file_date, parent_dir FROM hub_files WHERE {where} "
        "ORDER BY category, mtime DESC, rel_path LIMIT ? OFFSET ?",
        [*params, max(1, min(int(limit), 500)), max(0, int(offset))],
    ).fetchall()
    return {"count": len(rows), "total": total, "items": [dict(row) for row in rows]}


def directory_tree(conn, *, max_dirs: int = 240) -> dict[str, Any]:
    sid = _scan_id(conn, None)
    if sid is None:
        return {"categories": []}
    rows = conn.execute(
        "SELECT category, parent_dir, COUNT(*) AS count, SUM(size_bytes) AS size_bytes, "
        "SUM(CASE WHEN hash_status='skipped_large' THEN 1 ELSE 0 END) AS skipped_large "
        "FROM hub_files WHERE scan_id = ? GROUP BY category, parent_dir ORDER BY category, parent_dir",
        (sid,),
    ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["category"], []).append(dict(row))
    order = {cat: idx for idx, cat in enumerate(CATEGORIES)}
    categories = []
    for category in sorted(grouped, key=lambda c: order.get(c, 99)):
        dirs = grouped[category]
        categories.append(
            {
                "category": category,
                "count": sum(int(item["count"]) for item in dirs),
                "size_bytes": sum(int(item["size_bytes"] or 0) for item in dirs),
                "dirs": dirs[:max_dirs],
                "dirs_total": len(dirs),
            }
        )
    return {"categories": categories}


def list_findings(conn, *, kind: str = "", limit: int = 200) -> dict[str, Any]:
    sid = _scan_id(conn, None)
    if sid is None:
        return {"count": 0, "items": []}
    clauses = ["scan_id = ?"]
    params: list[Any] = [sid]
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    rows = conn.execute(
        "SELECT id, kind, severity, title, detail, task_no, file_ids_json, verified, created_at "
        f"FROM hub_findings WHERE {' AND '.join(clauses)} "
        "ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id LIMIT ?",
        [*params, max(1, min(int(limit), 500))],
    ).fetchall()
    return {"count": len(rows), "items": [dict(row) for row in rows]}


def verify_finding(conn, finding_id: int, *, verified: bool = True) -> dict[str, Any] | None:
    updated = conn.execute(
        "UPDATE hub_findings SET verified = ? WHERE id = ?",
        (1 if verified else 0, int(finding_id)),
    )
    if updated.rowcount == 0:
        return None
    conn.commit()
    row = conn.execute(
        "SELECT id, kind, severity, title, detail, task_no, file_ids_json, verified, created_at "
        "FROM hub_findings WHERE id = ?",
        (int(finding_id),),
    ).fetchone()
    return dict(row) if row else None


def list_links(conn, *, status: str = "", limit: int = 200) -> dict[str, Any]:
    sid = _scan_id(conn, None)
    if sid is None:
        return {"count": 0, "items": []}
    clauses = ["l.scan_id = ?"]
    params: list[Any] = [sid]
    if status:
        clauses.append("l.status = ?")
        params.append(status)
    rows = conn.execute(
        "SELECT l.id, l.figure_file_id, l.data_file_id, l.script_file_id, l.manuscript_file_id, "
        "l.chapter, l.confidence, l.status, l.note, "
        "f.name AS figure_name, f.rel_path AS figure_path, "
        "d.name AS data_name, d.rel_path AS data_path, "
        "s.name AS script_name, s.rel_path AS script_path, "
        "m.name AS manuscript_name, m.rel_path AS manuscript_path "
        "FROM hub_links l JOIN hub_files f ON f.id = l.figure_file_id "
        "LEFT JOIN hub_files d ON d.id = l.data_file_id "
        "LEFT JOIN hub_files s ON s.id = l.script_file_id "
        "LEFT JOIN hub_files m ON m.id = l.manuscript_file_id "
        f"WHERE {' AND '.join(clauses)} ORDER BY l.id LIMIT ?",
        [*params, max(1, min(int(limit), 500))],
    ).fetchall()
    return {"count": len(rows), "items": [dict(row) for row in rows]}


def confirm_link(conn, link_id: int, *, chapter: str | None = None) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM hub_links WHERE id = ?", (int(link_id),)).fetchone()
    if row is None:
        return None
    next_chapter = (chapter or "").strip() or row["chapter"]
    conn.execute(
        "UPDATE hub_links SET chapter = ?, status = 'confirmed' WHERE id = ?",
        (next_chapter, int(link_id)),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM hub_links WHERE id = ?", (int(link_id),)).fetchone()
    return dict(updated) if updated else None


def _file_dict(row) -> dict[str, Any]:
    return dict(row)


def provenance(conn, file_id: int) -> dict[str, Any] | None:
    sid = _scan_id(conn, None)
    if sid is None:
        return None
    row = conn.execute(
        "SELECT id, rel_path, abs_path, name, category, ext, size_bytes, mtime, sha256, "
        "hash_status, task_no, file_date, parent_dir FROM hub_files WHERE scan_id = ? AND id = ?",
        (sid, int(file_id)),
    ).fetchone()
    if row is None:
        return None
    target = _file_dict(row)
    chain: list[dict[str, Any]] = []

    def fetch(fid: int | None) -> dict[str, Any] | None:
        if not fid:
            return None
        found = conn.execute(
            "SELECT id, rel_path, name, category, ext, size_bytes, mtime, task_no, file_date "
            "FROM hub_files WHERE scan_id = ? AND id = ?",
            (sid, int(fid)),
        ).fetchone()
        return _file_dict(found) if found else None

    links: list[dict[str, Any]] = []
    if target["category"] == "图":
        for link in conn.execute(
            "SELECT * FROM hub_links WHERE scan_id = ? AND figure_file_id = ?",
            (sid, target["id"]),
        ).fetchall():
            links.append(dict(link))
            manuscript = fetch(link["manuscript_file_id"])
            script = fetch(link["script_file_id"])
            data = fetch(link["data_file_id"])
            if manuscript:
                chain.append({**manuscript, "role": f"稿件章节 · {link['chapter']}"})
            if script:
                chain.append({**script, "role": "分析脚本"})
            if data:
                chain.append({**data, "role": "数据源"})
    else:
        key = {"原始数据": "data_file_id", "处理后": "data_file_id", "表": "data_file_id", "分析结果": "data_file_id", "脚本": "script_file_id", "稿件": "manuscript_file_id"}.get(
            target["category"], ""
        )
        if key:
            for link in conn.execute(
                f"SELECT * FROM hub_links WHERE scan_id = ? AND {key} = ?", (sid, target["id"])
            ).fetchall():
                links.append(dict(link))
                figure = fetch(link["figure_file_id"])
                if figure:
                    chain.append({**figure, "role": "衍生图件"})
            # 数据/脚本的来源脚本或数据
            if key == "data_file_id":
                for link in links:
                    script = fetch(link.get("script_file_id"))
                    if script and all(item["id"] != script["id"] for item in chain):
                        chain.append({**script, "role": "分析脚本"})
    chain.append({**target, "role": f"当前文件 · {target['category']}"})
    # 去重并保持 稿件→脚本→数据→图→当前
    seen: set[int] = set()
    unique_chain = []
    for item in chain:
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        unique_chain.append(item)
    siblings = [
        dict(r)
        for r in conn.execute(
            "SELECT id, rel_path, name, category, size_bytes, mtime, file_date, task_no "
            "FROM hub_files WHERE scan_id = ? AND id != ? AND category = ? AND task_no = ? "
            "ORDER BY mtime DESC LIMIT 12",
            (sid, target["id"], target["category"], target["task_no"]),
        ).fetchall()
    ] if target["task_no"] else []
    return {
        "schema": "provenio.hub_provenance/1",
        "file": target,
        "chain": unique_chain,
        "links": links,
        "siblings": siblings,
    }


def latest_versions(conn, query: str, *, limit: int = 20) -> dict[str, Any]:
    sid = _scan_id(conn, None)
    if sid is None:
        return {"query": query, "latest": None, "ancestors": []}
    needle = f"%{query.strip()}%"
    matches = [
        dict(row)
        for row in conn.execute(
            "SELECT id, rel_path, name, category, ext, size_bytes, mtime, task_no, file_date, "
            "hash_status FROM hub_files WHERE scan_id = ? AND "
            "(rel_path LIKE ? OR task_no LIKE ? OR name LIKE ?) ORDER BY id",
            (sid, needle, needle, needle),
        ).fetchall()
    ]
    if not matches:
        return {"query": query, "latest": None, "ancestors": []}
    latest = _pick_latest(matches)
    assert latest is not None
    keys = set()
    if latest.get("task_no"):
        keys.add(("task", latest["task_no"]))
    stem = _stem_key(latest["name"])
    if stem:
        keys.add(("stem", stem))
    ancestors: list[dict[str, Any]] = []
    for row in conn.execute(
        "SELECT id, rel_path, name, category, ext, size_bytes, mtime, task_no, file_date, hash_status "
        "FROM hub_files WHERE scan_id = ? AND id != ?",
        (sid, latest["id"]),
    ).fetchall():
        item = dict(row)
        same_task = bool(item.get("task_no")) and ("task", item["task_no"]) in keys
        other_stem = _stem_key(item["name"])
        same_stem = bool(stem) and bool(other_stem) and (
            other_stem == stem or other_stem.startswith(stem) or stem.startswith(other_stem)
        )
        if same_task or same_stem:
            ancestors.append(item)
    ancestors.sort(key=lambda item: (item.get("file_date") or "", item.get("mtime") or 0.0), reverse=True)
    return {
        "query": query,
        "latest": latest,
        "ancestors": ancestors[: max(1, min(int(limit), 100))],
        "match_count": len(matches),
    }
