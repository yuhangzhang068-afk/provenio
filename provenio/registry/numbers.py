"""PF1 数字绑定的档案库读写：稿件、数值主张、候选、确认绑定、账本与过期。

所有函数只操作档案库；读取稿件与结果表内容由 `provenio.adapters.binding` 负责，
调用 agent-crosscheck 由 `provenio.adapters.crosscheck` 负责。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_STORED_CANDIDATES = 50
CHUNK = 1024 * 1024


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _event(
    conn: sqlite3.Connection,
    *,
    manuscript_id: int | None,
    claim_id: int | None,
    action: str,
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO binding_events(ts, manuscript_id, claim_id, action, detail_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            _now(),
            manuscript_id,
            claim_id,
            action,
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
        ),
    )


# ---- 写入 ----


def save_manuscript(
    conn: sqlite3.Connection,
    *,
    title: str,
    path: str,
    fmt: str,
    sha256: str,
    tables_dir: str,
    claims: list[dict[str, Any]],
    project_id: int | None = None,
) -> int:
    """登记（或重新抽取）一份稿件：替换旧主张与候选，保留 manuscript id 不变。"""
    now = _now()
    existing = conn.execute("SELECT id FROM manuscripts WHERE path=?", (path,)).fetchone()
    if existing is not None:
        manuscript_id = int(existing["id"])
        conn.execute(
            "UPDATE manuscripts SET title=?, format=?, sha256=?, tables_dir=?, updated_at=? "
            "WHERE id=?",
            (title, fmt, sha256, tables_dir, now, manuscript_id),
        )
        conn.execute("DELETE FROM manuscript_claims WHERE manuscript_id=?", (manuscript_id,))
    else:
        cur = conn.execute(
            "INSERT INTO manuscripts(project_id, title, path, format, sha256, tables_dir, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (project_id, title, path, fmt, sha256, tables_dir, now, now),
        )
        manuscript_id = int(cur.lastrowid)

    for ordinal, claim in enumerate(claims, start=1):
        cur = conn.execute(
            "INSERT INTO manuscript_claims(manuscript_id, ordinal, line, char_start, char_end, "
            "value_text, number, unit, kind, context, match_status, candidate_total, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                manuscript_id,
                ordinal,
                int(claim.get("line") or 1),
                int(claim.get("char_start") or 0),
                int(claim.get("char_end") or 0),
                str(claim["value_text"]),
                float(claim["number"]),
                claim.get("unit"),
                str(claim.get("kind") or "number"),
                str(claim.get("context") or ""),
                str(claim["match_status"]),
                int(claim.get("candidate_total") or len(claim.get("candidates") or [])),
                now,
                now,
            ),
        )
        claim_id = int(cur.lastrowid)
        candidates = claim.get("candidates") or []
        conn.executemany(
            "INSERT INTO claim_candidates(claim_id, table_path, sheet, cell, value_text, "
            "value_number) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    claim_id,
                    item["table_path"],
                    item.get("sheet"),
                    item["cell"],
                    str(item["value_text"]),
                    float(item["value_number"]),
                )
                for item in candidates[:MAX_STORED_CANDIDATES]
            ],
        )
    _event(
        conn,
        manuscript_id=manuscript_id,
        claim_id=None,
        action="extract",
        detail={"claims": len(claims), "sha256": sha256},
    )
    conn.commit()
    return manuscript_id


def _resolve_path(tables_dir: str, value: str | None) -> str | None:
    """相对路径按结果表目录解析，绝对路径原样使用。"""
    if not value:
        return None
    candidate = Path(value)
    if candidate.is_absolute():
        return str(candidate)
    return str(Path(tables_dir) / candidate)


def confirm_claim(
    conn: sqlite3.Connection,
    claim_id: int,
    *,
    table_path: str,
    sheet: str | None = None,
    cell: str,
    script_path: str | None = None,
    input_paths: list[str] | None = None,
) -> dict[str, Any]:
    """人工确认一个数字绑定到候选单元格；登记来源表、脚本与输入数据的哈希。"""
    claim = conn.execute(
        "SELECT c.*, m.tables_dir, m.title AS manuscript_title FROM manuscript_claims c "
        "JOIN manuscripts m ON m.id=c.manuscript_id WHERE c.id=?",
        (claim_id,),
    ).fetchone()
    if claim is None:
        raise ValueError(f"数字主张 {claim_id} 不存在")
    candidate = conn.execute(
        "SELECT * FROM claim_candidates WHERE claim_id=? AND table_path=? AND "
        "COALESCE(sheet, '')=? AND cell=?",
        (claim_id, table_path, sheet or "", cell),
    ).fetchone()
    if candidate is None:
        raise ValueError("所选单元格不是该数字的候选来源，不能确认")
    tables_dir = claim["tables_dir"]
    table_abs = Path(_resolve_path(tables_dir, table_path) or "")
    if not table_abs.is_file():
        raise ValueError(f"来源表不存在：{table_path}")

    files: list[tuple[str, str]] = [("table", str(table_abs))]
    if script_path:
        script_abs_path = Path(_resolve_path(tables_dir, script_path) or "")
        if not script_abs_path.is_file():
            raise ValueError(f"脚本不存在：{script_path}")
        files.append(("script", str(script_abs_path)))
    inputs = [item for item in (input_paths or []) if item]
    for input_path in inputs:
        input_abs = Path(_resolve_path(tables_dir, input_path) or "")
        if not input_abs.is_file():
            raise ValueError(f"输入数据不存在：{input_path}")
        files.append(("input", str(input_abs)))

    now = _now()
    conn.execute("DELETE FROM claim_files WHERE claim_id=?", (claim_id,))
    for role, abs_path in files:
        conn.execute(
            "INSERT INTO claim_files(claim_id, role, path, sha256) VALUES (?, ?, ?, ?)",
            (claim_id, role, abs_path, sha256_file(abs_path)),
        )
    conn.execute(
        "UPDATE manuscript_claims SET status='confirmed', source_path=?, source_sheet=?, "
        "source_cell=?, source_value=?, script_path=?, input_paths_json=?, confirmed_at=?, "
        "stale_reason=NULL, crosscheck_verdict=NULL, crosscheck_detail=NULL, "
        "crosscheck_at=NULL, updated_at=? WHERE id=?",
        (
            table_path,
            sheet,
            cell,
            candidate["value_text"],
            script_path,
            json.dumps(inputs, ensure_ascii=False),
            now,
            now,
            claim_id,
        ),
    )
    _event(
        conn,
        manuscript_id=int(claim["manuscript_id"]),
        claim_id=claim_id,
        action="confirm",
        detail={
            "value_text": claim["value_text"],
            "number": float(claim["number"]),
            "table_path": table_path,
            "sheet": sheet,
            "cell": cell,
            "source_value": candidate["value_text"],
            "script_path": script_path,
            "input_paths": inputs,
        },
    )
    conn.commit()
    return get_claim(conn, claim_id) or {}


def unbind_claim(conn: sqlite3.Connection, claim_id: int) -> dict[str, Any]:
    """解除确认：回到待确认，清除来源与文件指纹。"""
    claim = conn.execute(
        "SELECT id, manuscript_id, value_text FROM manuscript_claims WHERE id=?", (claim_id,)
    ).fetchone()
    if claim is None:
        raise ValueError(f"数字主张 {claim_id} 不存在")
    conn.execute("DELETE FROM claim_files WHERE claim_id=?", (claim_id,))
    conn.execute(
        "UPDATE manuscript_claims SET status='unbound', source_path=NULL, source_sheet=NULL, "
        "source_cell=NULL, source_value=NULL, script_path=NULL, input_paths_json='[]', "
        "confirmed_at=NULL, stale_reason=NULL, crosscheck_verdict=NULL, "
        "crosscheck_detail=NULL, crosscheck_at=NULL, updated_at=? WHERE id=?",
        (_now(), claim_id),
    )
    _event(
        conn,
        manuscript_id=int(claim["manuscript_id"]),
        claim_id=claim_id,
        action="unbind",
        detail={"value_text": claim["value_text"]},
    )
    conn.commit()
    return get_claim(conn, claim_id) or {}


def set_crosscheck(conn: sqlite3.Connection, claim_id: int, *, verdict: str, detail: str) -> None:
    """记下一次 agent-crosscheck 的判定。"""
    claim = conn.execute(
        "SELECT manuscript_id, status FROM manuscript_claims WHERE id=?", (claim_id,)
    ).fetchone()
    if claim is None:
        raise ValueError(f"数字主张 {claim_id} 不存在")
    conn.execute(
        "UPDATE manuscript_claims SET crosscheck_verdict=?, crosscheck_detail=?, "
        "crosscheck_at=?, updated_at=? WHERE id=?",
        (verdict, detail, _now(), _now(), claim_id),
    )
    _event(
        conn,
        manuscript_id=int(claim["manuscript_id"]),
        claim_id=claim_id,
        action="crosscheck",
        detail={"verdict": verdict, "detail": detail},
    )
    conn.commit()


# ---- 过期检测 ----


def _display_path(path: str, tables_dir: str) -> str:
    try:
        return Path(path).relative_to(Path(tables_dir)).as_posix()
    except ValueError:
        return Path(path).name


def refresh_staleness(
    conn: sqlite3.Connection, manuscript_id: int | None = None
) -> list[dict[str, Any]]:
    """重算已确认绑定的文件哈希：有任何文件变化即标 stale，恢复则回到 confirmed。

    返回当前所有 stale 主张的摘要列表。
    """
    where = "c.status IN ('confirmed', 'stale')"
    params: tuple[Any, ...] = ()
    if manuscript_id is not None:
        where += " AND c.manuscript_id=?"
        params = (manuscript_id,)
    rows = conn.execute(
        "SELECT c.id, c.manuscript_id, c.status, c.value_text, c.stale_reason, m.tables_dir, "
        "m.title AS manuscript_title FROM manuscript_claims c "
        f"JOIN manuscripts m ON m.id=c.manuscript_id WHERE {where} ORDER BY c.id",
        params,
    ).fetchall()
    stale: list[dict[str, Any]] = []
    for row in rows:
        claim_id = int(row["id"])
        files = conn.execute(
            "SELECT role, path, sha256 FROM claim_files WHERE claim_id=? ORDER BY role, path",
            (claim_id,),
        ).fetchall()
        changed: list[dict[str, str]] = []
        for item in files:
            path = item["path"]
            try:
                current = sha256_file(path)
            except OSError:
                current = None
            if current != item["sha256"]:
                changed.append(
                    {
                        "role": item["role"],
                        "path": _display_path(path, row["tables_dir"]),
                        "before": item["sha256"][:12],
                        "after": current[:12] if current else "缺失",
                    }
                )
        now_status = "stale" if changed else "confirmed"
        reason = None
        if changed:
            labels = {"table": "来源表", "script": "脚本", "input": "输入数据"}
            parts = [
                f"{labels.get(item['role'], item['role'])} {item['path']} 已变化"
                for item in changed
            ]
            reason = "；".join(parts)
            stale.append(
                {
                    "claim_id": claim_id,
                    "manuscript_id": int(row["manuscript_id"]),
                    "manuscript_title": row["manuscript_title"],
                    "value_text": row["value_text"],
                    "reason": reason,
                    "changed": changed,
                }
            )
        if now_status != row["status"]:
            conn.execute(
                "UPDATE manuscript_claims SET status=?, stale_reason=?, updated_at=? WHERE id=?",
                (now_status, reason, _now(), claim_id),
            )
            _event(
                conn,
                manuscript_id=int(row["manuscript_id"]),
                claim_id=claim_id,
                action="stale" if changed else "recovered",
                detail={"changed": changed} if changed else {},
            )
    conn.commit()
    return stale


# ---- 读取 ----


def _counts(conn: sqlite3.Connection, manuscript_id: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT match_status, status, crosscheck_verdict, COUNT(*) AS n "
        "FROM manuscript_claims WHERE manuscript_id=? GROUP BY match_status, status, "
        "crosscheck_verdict",
        (manuscript_id,),
    ).fetchall()
    counts = {
        "total": 0,
        "unique": 0,
        "ambiguous": 0,
        "no_source": 0,
        "unbound": 0,
        "confirmed": 0,
        "stale": 0,
        "mismatch": 0,
    }
    for row in rows:
        n = int(row["n"])
        counts["total"] += n
        counts[str(row["match_status"])] += n
        counts[str(row["status"])] += n
        if row["crosscheck_verdict"] == "REFUTED":
            counts["mismatch"] += n
    with_candidate = counts["unique"] + counts["ambiguous"]
    counts["with_candidate"] = with_candidate
    counts["candidate_coverage"] = (
        round(with_candidate / counts["total"], 4) if counts["total"] else 0.0
    )
    counts["unique_rate"] = round(counts["unique"] / counts["total"], 4) if counts["total"] else 0.0
    return counts


def _manuscript_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "path": row["path"],
        "format": row["format"],
        "sha256": row["sha256"],
        "tables_dir": row["tables_dir"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_manuscripts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM manuscripts ORDER BY id DESC").fetchall()
    items = []
    for row in rows:
        item = _manuscript_dict(row)
        item["counts"] = _counts(conn, int(row["id"]))
        items.append(item)
    return items


def get_manuscript(conn: sqlite3.Connection, manuscript_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM manuscripts WHERE id=?", (manuscript_id,)).fetchone()
    if row is None:
        return None
    item = _manuscript_dict(row)
    item["counts"] = _counts(conn, manuscript_id)
    return item


def _candidate_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "table_path": row["table_path"],
        "sheet": row["sheet"],
        "cell": row["cell"],
        "value_text": row["value_text"],
        "value_number": float(row["value_number"]),
    }


def _files_for(conn: sqlite3.Connection, claim_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT role, path, sha256 FROM claim_files WHERE claim_id=? ORDER BY role, path",
        (claim_id,),
    ).fetchall()
    files = []
    for row in rows:
        path = row["path"]
        exists = Path(path).is_file()
        current = None
        if exists:
            try:
                current = sha256_file(path)
            except OSError:
                exists = False
        files.append(
            {
                "role": row["role"],
                "path": path,
                "sha256": row["sha256"],
                "exists": exists,
                "changed": (current != row["sha256"]) if exists else True,
            }
        )
    return files


def claim_detail(conn: sqlite3.Connection, claim_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT c.*, m.title AS manuscript_title, m.tables_dir, m.path AS manuscript_path "
        "FROM manuscript_claims c JOIN manuscripts m ON m.id=c.manuscript_id WHERE c.id=?",
        (claim_id,),
    ).fetchone()
    if row is None:
        return None
    candidates = conn.execute(
        "SELECT * FROM claim_candidates WHERE claim_id=? ORDER BY table_path, sheet, cell",
        (claim_id,),
    ).fetchall()
    input_paths: list[str] = []
    try:
        input_paths = json.loads(row["input_paths_json"] or "[]")
    except json.JSONDecodeError:
        input_paths = []
    events = []
    for event in conn.execute(
        "SELECT id, ts, action, detail_json FROM binding_events WHERE claim_id=? ORDER BY id",
        (claim_id,),
    ).fetchall():
        try:
            detail = json.loads(event["detail_json"] or "{}")
        except json.JSONDecodeError:
            detail = {}
        events.append(
            {"id": int(event["id"]), "ts": event["ts"], "action": event["action"], "detail": detail}
        )
    return {
        "id": int(row["id"]),
        "manuscript_id": int(row["manuscript_id"]),
        "manuscript_title": row["manuscript_title"],
        "manuscript_path": row["manuscript_path"],
        "tables_dir": row["tables_dir"],
        "ordinal": int(row["ordinal"]),
        "line": int(row["line"]),
        "char_start": int(row["char_start"]),
        "char_end": int(row["char_end"]),
        "value_text": row["value_text"],
        "number": float(row["number"]),
        "unit": row["unit"],
        "kind": row["kind"],
        "context": row["context"],
        "match_status": row["match_status"],
        "candidate_total": int(row["candidate_total"]),
        "status": row["status"],
        "source_path": row["source_path"],
        "source_sheet": row["source_sheet"],
        "source_cell": row["source_cell"],
        "source_value": row["source_value"],
        "script_path": row["script_path"],
        "input_paths": input_paths,
        "confirmed_at": row["confirmed_at"],
        "stale_reason": row["stale_reason"],
        "crosscheck_verdict": row["crosscheck_verdict"],
        "crosscheck_detail": row["crosscheck_detail"],
        "crosscheck_at": row["crosscheck_at"],
        "candidates": [_candidate_dict(item) for item in candidates],
        "files": _files_for(conn, claim_id),
        "events": events,
    }


def get_claim(conn: sqlite3.Connection, claim_id: int) -> dict[str, Any] | None:
    return claim_detail(conn, claim_id)


def manuscript_claims(conn: sqlite3.Connection, manuscript_id: int) -> list[dict[str, Any]]:
    """稿件的全部主张（含候选），按稿件顺序。"""
    rows = conn.execute(
        "SELECT id FROM manuscript_claims WHERE manuscript_id=? ORDER BY ordinal",
        (manuscript_id,),
    ).fetchall()
    claims = []
    for row in rows:
        detail = claim_detail(conn, int(row["id"]))
        if detail is not None:
            detail.pop("events", None)
            detail.pop("files", None)
            claims.append(detail)
    return claims


def pending_numbers(conn: sqlite3.Connection) -> dict[str, Any]:
    """待处理：未确认（唯一匹配 / 多候选 / 无来源）、过期、被 crosscheck 判为不一致的数字。"""
    rows = conn.execute(
        "SELECT c.*, m.title AS manuscript_title FROM manuscript_claims c "
        "JOIN manuscripts m ON m.id=c.manuscript_id "
        "WHERE c.status IN ('unbound', 'stale') OR c.crosscheck_verdict='REFUTED' "
        "ORDER BY c.manuscript_id, c.ordinal"
    ).fetchall()
    items: list[dict[str, Any]] = []
    counts = {
        "unbound_unique": 0,
        "unbound_ambiguous": 0,
        "unbound_no_source": 0,
        "unbound": 0,
        "stale": 0,
        "mismatch": 0,
    }
    for row in rows:
        status = row["status"]
        verdict = row["crosscheck_verdict"]
        if status == "unbound":
            counts["unbound"] += 1
            if row["match_status"] == "unique":
                counts["unbound_unique"] += 1
            elif row["match_status"] == "ambiguous":
                counts["unbound_ambiguous"] += 1
            else:
                counts["unbound_no_source"] += 1
        if status == "stale":
            counts["stale"] += 1
        if verdict == "REFUTED":
            counts["mismatch"] += 1
        if status == "stale":
            action = "recheck"
        elif verdict == "REFUTED":
            action = "resolve_mismatch"
        else:
            action = "confirm"
        items.append(
            {
                "claim_id": int(row["id"]),
                "manuscript_id": int(row["manuscript_id"]),
                "manuscript_title": row["manuscript_title"],
                "line": int(row["line"]),
                "value_text": row["value_text"],
                "unit": row["unit"],
                "kind": row["kind"],
                "context": row["context"],
                "match_status": row["match_status"],
                "status": status,
                "crosscheck_verdict": verdict,
                "candidate_total": int(row["candidate_total"]),
                "reason": row["stale_reason"] or row["crosscheck_detail"] or "",
                "action": action,
            }
        )
    return {"counts": counts, "count": len(items), "items": items}
