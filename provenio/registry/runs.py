"""分析运行、图件卡与审计账本的档案层读写（PW-W2 / W3）。"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- audit_log
def add_audit(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: int,
    action: str,
    detail: dict[str, Any] | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO audit_log(entity_type, entity_id, action, detail_json, created_at)"
        " VALUES (?,?,?,?,?)",
        (
            entity_type,
            int(entity_id),
            action,
            json.dumps(detail or {}, ensure_ascii=False),
            now_iso(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_audit(
    conn: sqlite3.Connection,
    *,
    entity_type: str | None = None,
    entity_id: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    args: list[Any] = []
    if entity_type:
        clauses.append("entity_type = ?")
        args.append(entity_type)
    if entity_id is not None:
        clauses.append("entity_id = ?")
        args.append(int(entity_id))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM audit_log{where} ORDER BY id DESC LIMIT ?", (*args, int(limit))
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["detail"] = _loads(item.pop("detail_json"), {})
        out.append(item)
    return out


def _loads(raw: str | None, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (TypeError, json.JSONDecodeError):
        return fallback


# ------------------------------------------------------------ analysis_runs
def create_run(
    conn: sqlite3.Connection,
    *,
    dataset_id: int,
    dataset_version_id: int | None,
    recipe_id: str,
    recipe_name: str,
    recipe_version: str,
    params: dict[str, Any],
    input_sha256: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO analysis_runs(dataset_id, dataset_version_id, recipe_id, recipe_name,"
        " recipe_version, params_json, status, input_sha256, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (
            int(dataset_id),
            int(dataset_version_id) if dataset_version_id is not None else None,
            recipe_id,
            recipe_name,
            recipe_version,
            json.dumps(params, ensure_ascii=False),
            "running",
            input_sha256,
            now_iso(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    error: str = "",
    methods: str = "",
    summary: list[dict[str, Any]] | None = None,
    tables: list[dict[str, Any]] | None = None,
    figures: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    duration_ms: int = 0,
) -> None:
    conn.execute(
        "UPDATE analysis_runs SET status=?, error=?, methods=?, summary_json=?, tables_json=?,"
        " figures_json=?, warnings_json=?, duration_ms=?, finished_at=? WHERE id=?",
        (
            status,
            error,
            methods,
            json.dumps(summary or [], ensure_ascii=False),
            json.dumps(tables or [], ensure_ascii=False),
            json.dumps(figures or [], ensure_ascii=False),
            json.dumps(warnings or [], ensure_ascii=False),
            int(duration_ms),
            now_iso(),
            int(run_id),
        ),
    )
    conn.commit()


def _run_row(row: sqlite3.Row, *, detail: bool = True) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": int(row["id"]),
        "dataset_id": int(row["dataset_id"]),
        "dataset_version_id": row["dataset_version_id"],
        "recipe_id": row["recipe_id"],
        "recipe_name": row["recipe_name"],
        "recipe_version": row["recipe_version"],
        "status": row["status"],
        "error": row["error"],
        "input_sha256": row["input_sha256"],
        "duration_ms": int(row["duration_ms"]),
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
        "summary": _loads(row["summary_json"], []),
        "params": _loads(row["params_json"], {}),
    }
    if detail:
        item["methods"] = row["methods"]
        item["tables"] = _loads(row["tables_json"], [])
        item["figures"] = _loads(row["figures_json"], [])
        item["warnings"] = _loads(row["warnings_json"], [])
    else:
        item["table_count"] = len(_loads(row["tables_json"], []))
        item["figure_count"] = len(_loads(row["figures_json"], []))
    return item


def get_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT r.*, d.name AS dataset_name, v.version_no AS version_no"
        " FROM analysis_runs r LEFT JOIN datasets d ON d.id = r.dataset_id"
        " LEFT JOIN dataset_versions v ON v.id = r.dataset_version_id WHERE r.id = ?",
        (int(run_id),),
    ).fetchone()
    if row is None:
        return None
    item = _run_row(row, detail=True)
    item["dataset_name"] = row["dataset_name"] or ""
    item["version_no"] = row["version_no"]
    return item


def list_runs(
    conn: sqlite3.Connection, *, dataset_id: int | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    args: list[Any] = []
    if dataset_id is not None:
        clauses.append("r.dataset_id = ?")
        args.append(int(dataset_id))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        "SELECT r.*, d.name AS dataset_name, v.version_no AS version_no"
        " FROM analysis_runs r LEFT JOIN datasets d ON d.id = r.dataset_id"
        f" LEFT JOIN dataset_versions v ON v.id = r.dataset_version_id{where}"
        " ORDER BY r.id DESC LIMIT ?",
        (*args, int(limit)),
    ).fetchall()
    out = []
    for row in rows:
        item = _run_row(row, detail=False)
        item["dataset_name"] = row["dataset_name"] or ""
        item["version_no"] = row["version_no"]
        out.append(item)
    return out


def delete_run(conn: sqlite3.Connection, run_id: int) -> bool:
    cur = conn.execute("DELETE FROM analysis_runs WHERE id = ?", (int(run_id),))
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- figures
def _figure_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "source": row["source"],
        "dataset_id": row["dataset_id"],
        "dataset_version_id": row["dataset_version_id"],
        "spec": _loads(row["spec_json"], {}),
        "style": row["style"],
        "run_id": row["run_id"],
        "figure_name": row["figure_name"],
        "note": row["note"],
        "created_at": row["created_at"],
    }


def create_figure(
    conn: sqlite3.Connection,
    *,
    title: str,
    source: str,
    spec: dict[str, Any],
    dataset_id: int | None = None,
    dataset_version_id: int | None = None,
    style: str = "paper",
    run_id: int | None = None,
    figure_name: str = "",
    note: str = "",
) -> int:
    cur = conn.execute(
        "INSERT INTO figures(title, source, dataset_id, dataset_version_id, spec_json, style,"
        " run_id, figure_name, note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            title,
            source,
            dataset_id,
            dataset_version_id,
            json.dumps(spec, ensure_ascii=False),
            style,
            run_id,
            figure_name,
            note,
            now_iso(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_figure(conn: sqlite3.Connection, figure_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM figures WHERE id = ?", (int(figure_id),)).fetchone()
    return _figure_row(row) if row else None


def list_figures(
    conn: sqlite3.Connection,
    *,
    query: str | None = None,
    dataset_id: int | None = None,
    run_id: int | None = None,
    style: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    args: list[Any] = []
    if query:
        clauses.append("(title LIKE ? OR note LIKE ? OR figure_name LIKE ?)")
        like = f"%{query}%"
        args += [like, like, like]
    if dataset_id is not None:
        clauses.append("dataset_id = ?")
        args.append(int(dataset_id))
    if run_id is not None:
        clauses.append("run_id = ?")
        args.append(int(run_id))
    if style:
        clauses.append("style = ?")
        args.append(style)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM figures{where} ORDER BY id DESC LIMIT ?", (*args, int(limit))
    ).fetchall()
    return [_figure_row(row) for row in rows]


def update_figure(
    conn: sqlite3.Connection, figure_id: int, fields: dict[str, Any]
) -> dict[str, Any] | None:
    allowed = {"title", "style", "note", "spec"}
    sets: list[str] = []
    args: list[Any] = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        if key == "spec":
            sets.append("spec_json = ?")
            args.append(json.dumps(value or {}, ensure_ascii=False))
        else:
            sets.append(f"{key} = ?")
            args.append(value)
    if not sets:
        return get_figure(conn, figure_id)
    args.append(int(figure_id))
    conn.execute(f"UPDATE figures SET {', '.join(sets)} WHERE id = ?", args)
    conn.commit()
    return get_figure(conn, figure_id)


def delete_figure(conn: sqlite3.Connection, figure_id: int) -> bool:
    cur = conn.execute("DELETE FROM figures WHERE id = ?", (int(figure_id),))
    conn.commit()
    return cur.rowcount > 0


# --------------------------------------------------------------- run_checks
def save_run_check(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    verified: int,
    total: int,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    conn.execute(
        "INSERT INTO run_checks(run_id, status, verified, total, detail_json, checked_at)"
        " VALUES (?,?,?,?,?,?)"
        " ON CONFLICT(run_id) DO UPDATE SET status=excluded.status, verified=excluded.verified,"
        " total=excluded.total, detail_json=excluded.detail_json, checked_at=excluded.checked_at",
        (
            int(run_id),
            status,
            int(verified),
            int(total),
            json.dumps(detail or {}, ensure_ascii=False),
            now_iso(),
        ),
    )
    conn.commit()
    return get_run_check(conn, run_id) or {}


def _check_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["detail"] = _loads(item.pop("detail_json"), {})
    return item


def get_run_check(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM run_checks WHERE run_id = ?", (int(run_id),)).fetchone()
    return _check_row(row) if row else None


def list_run_checks(
    conn: sqlite3.Connection, run_ids: list[int] | None = None
) -> dict[int, dict[str, Any]]:
    if run_ids is not None:
        if not run_ids:
            return {}
        marks = ",".join("?" for _ in run_ids)
        rows = conn.execute(
            f"SELECT * FROM run_checks WHERE run_id IN ({marks})", [int(r) for r in run_ids]
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM run_checks").fetchall()
    return {int(row["run_id"]): _check_row(row) for row in rows}


# ------------------------------------------------------------ run_executions
def save_run_execution(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    exit_code: int,
    script_kind: str,
    script: str,
    command: list[str] | None = None,
    stdout_tail: str = "",
    stderr_tail: str = "",
) -> dict[str, Any]:
    conn.execute(
        "INSERT INTO run_executions(run_id, exit_code, script_kind, script, command_json,"
        " stdout_tail, stderr_tail, recorded_at) VALUES (?,?,?,?,?,?,?,?)"
        " ON CONFLICT(run_id) DO UPDATE SET exit_code=excluded.exit_code,"
        " script_kind=excluded.script_kind, script=excluded.script,"
        " command_json=excluded.command_json, stdout_tail=excluded.stdout_tail,"
        " stderr_tail=excluded.stderr_tail, recorded_at=excluded.recorded_at",
        (
            int(run_id),
            int(exit_code),
            script_kind,
            script,
            json.dumps(command or [], ensure_ascii=False),
            stdout_tail[-4000:],
            stderr_tail[-4000:],
            now_iso(),
        ),
    )
    conn.commit()
    return get_run_execution(conn, run_id) or {}


def get_run_execution(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM run_executions WHERE run_id = ?", (int(run_id),)).fetchone()
    if row is None:
        return None
    item = dict(row)
    item["command"] = _loads(item.pop("command_json"), [])
    return item


def list_run_executions(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM run_executions").fetchall()
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        item = dict(row)
        item["command"] = _loads(item.pop("command_json"), [])
        out[int(row["run_id"])] = item
    return out


# ---------------------------------------------------------- figure_revisions
def _revision_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "figure_id": int(row["figure_id"]),
        "instruction": row["instruction"],
        "selection": _loads(row["selection_json"], {}) if row["selection_json"] else {},
        "changes": _loads(row["changes_json"], {}),
        "spec_before": _loads(row["spec_before_json"], {}),
        "spec_after": _loads(row["spec_after_json"], {}),
        "title_before": row["title_before"],
        "title_after": row["title_after"],
        "created_at": row["created_at"],
    }


def create_figure_revision(
    conn: sqlite3.Connection,
    figure_id: int,
    *,
    instruction: str,
    selection: dict[str, Any] | None,
    changes: dict[str, Any],
    spec_before: dict[str, Any],
    spec_after: dict[str, Any],
    title_before: str,
    title_after: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO figure_revisions(figure_id, instruction, selection_json, changes_json,"
        " spec_before_json, spec_after_json, title_before, title_after, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (
            int(figure_id),
            instruction,
            json.dumps(selection or {}, ensure_ascii=False),
            json.dumps(changes, ensure_ascii=False),
            json.dumps(spec_before, ensure_ascii=False),
            json.dumps(spec_after, ensure_ascii=False),
            title_before,
            title_after,
            now_iso(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_figure_revision(conn: sqlite3.Connection, revision_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM figure_revisions WHERE id = ?", (int(revision_id),)
    ).fetchone()
    return _revision_row(row) if row else None


def list_figure_revisions(conn: sqlite3.Connection, figure_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM figure_revisions WHERE figure_id = ? ORDER BY id DESC", (int(figure_id),)
    ).fetchall()
    return [_revision_row(row) for row in rows]


def count_figure_revisions(conn: sqlite3.Connection, figure_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM figure_revisions WHERE figure_id = ?", (int(figure_id),)
    ).fetchone()
    return int(row[0]) if row else 0
