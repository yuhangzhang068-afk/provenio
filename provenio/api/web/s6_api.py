"""S6 功能接口：血缘 DAG、运行对比、稿件差异、批量绑定、文献去重、导出、备份、撤销。"""

# ruff: noqa: E501

from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from provenio.api import numbers_ops, report_ops, undo_ops
from provenio.registry.runs import add_audit


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class BatchConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_ids: list[int] = Field(default_factory=list)


class DedupeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    merge: bool = False


class BackupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = "manual"


def lineage_graph(conn: sqlite3.Connection) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    datasets = conn.execute("SELECT id, name, is_offline, storage_kind FROM datasets").fetchall()
    for d in datasets:
        nodes.append({"id": f"d:{d['id']}", "kind": "data", "label": d["name"],
                      "status": "stale" if d["is_offline"] else "verified",
                      "detail": d["storage_kind"], "href": "/registry"})
    runs = conn.execute("SELECT id, dataset_id, recipe_name, status FROM analysis_runs").fetchall()
    for r in runs:
        nodes.append({"id": f"r:{r['id']}", "kind": "analysis", "label": f"#{r['id']} {r['recipe_name']}",
                      "status": "verified" if r["status"] == "ok" else "conflict",
                      "detail": r["status"], "href": "/modalities"})
        edges.append({"source": f"d:{r['dataset_id']}", "target": f"r:{r['id']}", "kind": "ran"})
    figures = conn.execute("SELECT id, title, dataset_id, run_id FROM figures").fetchall()
    for f in figures:
        nodes.append({"id": f"f:{f['id']}", "kind": "figure", "label": f["title"],
                      "status": "verified", "detail": "figure", "href": "/figures/library"})
        if f["dataset_id"]:
            edges.append({"source": f"d:{f['dataset_id']}", "target": f"f:{f['id']}", "kind": "plotted"})
        if f["run_id"]:
            edges.append({"source": f"r:{f['run_id']}", "target": f"f:{f['id']}", "kind": "produced"})
    manuscripts = conn.execute("SELECT id, title FROM manuscripts").fetchall()
    for m in manuscripts:
        nodes.append({"id": f"m:{m['id']}", "kind": "manuscript", "label": m["title"],
                      "status": "verified", "detail": "manuscript", "href": "/check/numbers"})
        claims = conn.execute(
            "SELECT id, value_text, status, crosscheck_verdict FROM manuscript_claims WHERE manuscript_id=?",
            (int(m["id"]),),
        ).fetchall()
        for c in claims:
            status = "conflict" if c["crosscheck_verdict"] == "REFUTED" else (
                "verified" if c["status"] == "confirmed" else (
                    "stale" if c["status"] == "stale" else "unbound"))
            nodes.append({"id": f"c:{c['id']}", "kind": "number", "label": c["value_text"], "status": status,
                          "detail": c["status"], "href": f"/check/numbers?manuscript={m['id']}&claim={c['id']}"})
            edges.append({"source": f"c:{c['id']}", "target": f"m:{m['id']}", "kind": "cited_in"})
    # 有 source_value 的已确认数字接到对应图件（仅按值精确相等，不猜）
    for c in conn.execute(
        "SELECT id, source_value FROM manuscript_claims WHERE status IN ('confirmed','stale') AND source_value IS NOT NULL"
    ).fetchall():
        for f in figures:
            if c["source_value"] and c["source_value"] in (f["title"] or ""):
                edges.append({"source": f"f:{f['id']}", "target": f"c:{c['id']}", "kind": "supports"})
    return {"schema": "provenio.lineage/1", "nodes": nodes, "edges": edges,
            "counts": {"nodes": len(nodes), "edges": len(edges)}}


def compare_runs(conn: sqlite3.Connection, left: int, right: int) -> dict[str, Any]:
    def load(run_id: int) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM analysis_runs WHERE id=?", (int(run_id),)).fetchone()
        if row is None:
            raise ValueError(f"运行 #{run_id} 不存在")
        item = dict(row)
        for key in ("params_json", "summary_json", "tables_json", "figures_json", "warnings_json"):
            try:
                item[key.removesuffix("_json")] = json.loads(item.pop(key) or "{}")
            except json.JSONDecodeError:
                item[key.removesuffix("_json")] = {}
        return item

    a, b = load(left), load(right)
    rows: list[dict[str, Any]] = []
    for key in sorted(set(a["params"]) | set(b["params"])):
        lv, rv = a["params"].get(key), b["params"].get(key)
        rows.append({"field": f"param.{key}", "group": "param", "left": lv, "right": rv, "same": lv == rv})
    for key in sorted(set(a["summary"]) | set(b["summary"])):
        lv, rv = a["summary"].get(key), b["summary"].get(key)
        rows.append({"field": f"summary.{key}", "group": "summary", "left": lv, "right": rv, "same": lv == rv})
    for key in ("status", "recipe_id", "dataset_id", "duration_ms", "input_sha256"):
        rows.append({"field": key, "group": "run", "left": a.get(key), "right": b.get(key),
                     "same": a.get(key) == b.get(key)})
    ltables = {t.get("name") or t.get("path") for t in (a["tables"] if isinstance(a["tables"], list) else [])}
    rtables = {t.get("name") or t.get("path") for t in (b["tables"] if isinstance(b["tables"], list) else [])}
    for name in sorted(x for x in (ltables | rtables) if x):
        rows.append({"field": f"table.{name}", "group": "artifact", "left": name in ltables,
                     "right": name in rtables, "same": (name in ltables) == (name in rtables)})
    return {"schema": "provenio.run_compare/1", "left": left, "right": right, "rows": rows,
            "different": sum(1 for row in rows if not row["same"]), "same": sum(1 for row in rows if row["same"])}


def version_diff(conn: sqlite3.Connection, left: int, right: int) -> dict[str, Any]:
    ms = {}
    for mid in (left, right):
        row = conn.execute("SELECT id, title FROM manuscripts WHERE id=?", (int(mid),)).fetchone()
        if row is None:
            raise ValueError(f"稿件 #{mid} 不存在")
        claims = [
            dict(r) for r in conn.execute(
                "SELECT id, line, value_text, unit, kind, status, context, source_path, source_cell "
                "FROM manuscript_claims WHERE manuscript_id=? ORDER BY ordinal, id",
                (int(mid),),
            ).fetchall()
        ]
        ms[mid] = {"title": row["title"], "claims": claims}
    left_values = [c["value_text"] + (c["unit"] or "") for c in ms[left]["claims"]]
    right_values = [c["value_text"] + (c["unit"] or "") for c in ms[right]["claims"]]
    sm = difflib.SequenceMatcher(a=left_values, b=right_values)
    changes: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        changes.append({
            "kind": tag,
            "left": ms[left]["claims"][i1:i2],
            "right": ms[right]["claims"][j1:j2],
        })
    unified = "\n".join(difflib.unified_diff(
        [c["context"] or c["value_text"] for c in ms[left]["claims"]],
        [c["context"] or c["value_text"] for c in ms[right]["claims"]],
        fromfile=f"manuscript-{left}", tofile=f"manuscript-{right}", lineterm="",
    ))
    return {"schema": "provenio.version_diff/1", "left": {"id": left, **ms[left]},
            "right": {"id": right, **ms[right]}, "changes": changes,
            "counts": {"left": len(left_values), "right": len(right_values),
                       "added": sum(len(c["right"]) for c in changes if c["kind"] in ("insert", "replace")),
                       "removed": sum(len(c["left"]) for c in changes if c["kind"] in ("delete", "replace"))},
            "unified": unified}


def batch_confirm(conn: sqlite3.Connection, manuscript_id: int, claim_ids: list[int]) -> dict[str, Any]:
    if conn.execute("SELECT id FROM manuscripts WHERE id=?", (int(manuscript_id),)).fetchone() is None:
        raise ValueError(f"稿件 #{manuscript_id} 不存在")
    confirmed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    before: list[dict[str, Any]] = []
    for cid in claim_ids:
        claim = conn.execute(
            "SELECT id, status, stale_reason FROM manuscript_claims WHERE id=? AND manuscript_id=?",
            (int(cid), int(manuscript_id)),
        ).fetchone()
        if claim is None:
            skipped.append({"claim_id": cid, "reason": "not_found"})
            continue
        if claim["status"] == "confirmed":
            skipped.append({"claim_id": cid, "reason": "already_confirmed"})
            continue
        cand = conn.execute(
            "SELECT table_path, sheet, cell FROM claim_candidates WHERE claim_id=? ORDER BY id LIMIT 1",
            (int(cid),),
        ).fetchone()
        if cand is None:
            skipped.append({"claim_id": cid, "reason": "no_candidate"})
            continue
        before.append({"id": int(cid), "status": claim["status"], "stale_reason": claim["stale_reason"]})
        try:
            updated = numbers_ops.confirm_claim(
                conn, int(cid), table_path=cand["table_path"], sheet=cand["sheet"],
                cell=cand["cell"], script_path=None, input_paths=[],
            )
        except Exception as exc:  # noqa: BLE001
            skipped.append({"claim_id": cid, "reason": str(exc)})
            continue
        confirmed.append({"claim_id": int(cid), "value_text": updated.get("value_text"),
                          "source_path": updated.get("source_path"), "source_cell": updated.get("source_cell")})
    if confirmed:
        after = []
        for item in before:
            row = conn.execute("SELECT status, stale_reason FROM manuscript_claims WHERE id=?", (item["id"],)).fetchone()
            if row:
                after.append({"id": item["id"], "status": row["status"], "stale_reason": row["stale_reason"]})
        undo_ops.record_undo(conn, f"批量确认 {len(confirmed)} 个数字（稿件 #{manuscript_id}）",
                             before={"claims": before}, after={"claims": after})
        add_audit(conn, "manuscript", int(manuscript_id), "batch_confirm",
                  {"confirmed": len(confirmed), "skipped": len(skipped)})
    return {"ok": True, "manuscript_id": int(manuscript_id), "confirmed": confirmed,
            "skipped": skipped, "confirmed_count": len(confirmed)}


def dedupe_library(conn: sqlite3.Connection, *, merge: bool = False) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT card_id, title, pdf_sha256, doi, corpus FROM paper ORDER BY card_id"
    ).fetchall()
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = (row["pdf_sha256"] or "").strip().lower() or (
            "".join(str(row["title"] or "").lower().split())
        )
        if not key:
            continue
        groups.setdefault(f"k:{key}", []).append(dict(row))
    duplicates = [g for g in groups.values() if len(g) > 1]
    merged = 0
    for group in duplicates:
        if not merge:
            continue
        keep = max(group, key=lambda item: int(item["card_id"]))
        losers = [item["card_id"] for item in group if item["card_id"] != keep["card_id"]]
        for old in losers:
            conn.execute("UPDATE passage SET paper_id=? WHERE paper_id=?", (keep["card_id"], old))
            conn.execute("DELETE FROM paper WHERE card_id=?", (old,))
            merged += 1
    if merge and merged:
        conn.commit()
    return {"schema": "provenio.library_dedupe/1", "total": len(rows),
            "duplicate_groups": duplicates, "duplicate_count": len(duplicates),
            "merged": merged, "mode": "merge" if merge else "report"}


def hash_manifest(conn: sqlite3.Connection, data_dir: Path) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for row in conn.execute(
        "SELECT dv.id, d.name, dv.version_no, dv.sha256, dv.stored_path FROM dataset_versions dv "
        "JOIN datasets d ON d.id=dv.dataset_id ORDER BY dv.id"
    ).fetchall():
        items.append({"kind": "dataset_version", "id": row["id"], "name": f"{row['name']} v{row['version_no']}",
                      "sha256": row["sha256"], "path": row["stored_path"]})
    for row in conn.execute("SELECT id, recipe_name, input_sha256 FROM analysis_runs ORDER BY id").fetchall():
        raw = str(row["input_sha256"] or "")
        digest = raw if len(raw) == 64 else hashlib.sha256(raw.encode()).hexdigest()
        items.append({"kind": "analysis_run", "id": row["id"], "name": row["recipe_name"], "sha256": digest})
    for row in conn.execute("SELECT id, title, spec_json FROM figures ORDER BY id").fetchall():
        items.append({"kind": "figure", "id": row["id"], "name": row["title"],
                      "sha256": hashlib.sha256((row["spec_json"] or "").encode()).hexdigest()})
    return {"schema": "provenio.hash_manifest/1", "generated_at": _now(), "data_dir": str(data_dir),
            "items": items, "count": len(items)}


def backup_database(db_path: Path, data_dir: Path, label: str = "manual") -> dict[str, Any]:
    backups = data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe_label = "".join(ch for ch in label if ch.isalnum() or ch in "-_")[:32] or "manual"
    target = backups / f"provenio-{stamp}-{safe_label}.db"
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = {"schema": "provenio.backup/1", "created_at": _now(), "file": target.name,
                "sha256": digest, "size_bytes": target.stat().st_size}
    (backups / f"{target.stem}.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _chrome() -> str | None:
    for candidate in (os.environ.get("CHROME_PATH"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      shutil.which("google-chrome"), shutil.which("chromium")):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def register_s6_routes(app: FastAPI, *, db, data_dir, db_path) -> None:
    @app.get("/api/s6/lineage", tags=["S6"])
    def api_lineage() -> dict[str, Any]:
        conn = db()
        try:
            return lineage_graph(conn)
        finally:
            conn.close()

    @app.get("/api/s6/runs/compare", tags=["S6"])
    def api_runs_compare(left: int = Query(...), right: int = Query(...)) -> dict[str, Any]:
        conn = db()
        try:
            return compare_runs(conn, left, right)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/s6/versions/diff", tags=["S6"])
    def api_versions_diff(left: int = Query(...), right: int = Query(...)) -> dict[str, Any]:
        conn = db()
        try:
            return version_diff(conn, left, right)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/s6/manuscripts/{manuscript_id}/claims/batch-confirm", tags=["S6"])
    def api_batch_confirm(manuscript_id: int, payload: BatchConfirmIn) -> dict[str, Any]:
        conn = db()
        try:
            return batch_confirm(conn, manuscript_id, payload.claim_ids)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/s6/library/dedupe", tags=["S6"])
    def api_library_dedupe(payload: DedupeIn) -> dict[str, Any]:
        conn = db()
        try:
            return dedupe_library(conn, merge=payload.merge)
        finally:
            conn.close()

    @app.get("/api/s6/export/hash-manifest", tags=["S6"])
    def api_hash_manifest() -> dict[str, Any]:
        conn = db()
        try:
            return hash_manifest(conn, Path(data_dir))
        finally:
            conn.close()

    @app.post("/api/s6/backup/export", tags=["S6"])
    def api_backup_export(payload: BackupIn) -> dict[str, Any]:
        return backup_database(Path(db_path), Path(data_dir), payload.label)

    @app.post("/api/s6/reports/{report_id}/pdf", tags=["S6"])
    def api_report_pdf(report_id: int) -> FileResponse:
        chrome = _chrome()
        if chrome is None:
            raise HTTPException(status_code=503, detail="本机未找到 Chrome，无法生成 PDF")
        conn = db()
        try:
            report_ops.export_site(conn, data_dir, report_id)
        except report_ops.ReportError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            conn.close()
        site = Path(data_dir) / "sites" / f"report_{int(report_id)}" / "index.html"
        pdf = site.with_name("report.pdf")
        proc = subprocess.run(
            [chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", site.as_uri()],
            capture_output=True, text=True, timeout=90,
        )
        if proc.returncode != 0 or not pdf.is_file():
            raise HTTPException(status_code=500, detail=f"PDF 打印失败：{proc.stderr[-300:]}")
        return FileResponse(pdf, media_type="application/pdf", filename=f"report-{report_id}.pdf")

    @app.get("/api/s6/history/actions", tags=["S6"])
    def api_history_actions(limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
        conn = db()
        try:
            return {"actions": undo_ops.list_actions(conn, limit=limit)}
        finally:
            conn.close()

    @app.post("/api/s6/history/undo", tags=["S6"])
    def api_history_undo() -> dict[str, Any]:
        conn = db()
        try:
            result = undo_ops.undo_last(conn)
            if result is None:
                raise HTTPException(status_code=409, detail="没有可撤销的动作")
            return result
        finally:
            conn.close()

    @app.post("/api/s6/history/redo", tags=["S6"])
    def api_history_redo() -> dict[str, Any]:
        conn = db()
        try:
            result = undo_ops.redo_last(conn)
            if result is None:
                raise HTTPException(status_code=409, detail="没有可重做的动作")
            return result
        finally:
            conn.close()
