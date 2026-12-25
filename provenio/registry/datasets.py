"""PW-W1 数据工作台档案层：数据集、版本、元数据与文件指纹。

只做档案库读写；表格解析、画像与文件落盘在适配器与接口编排层完成。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _version_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "version_no": int(row["version_no"]),
        "filename": row["filename"],
        "format": row["format"],
        "sha256": row["sha256"],
        "size_bytes": int(row["size_bytes"]),
        "rows": int(row["rows"]),
        "cols": int(row["cols"]),
        "source": row["source"],
        "note": row["note"],
        "created_at": row["created_at"],
    }


def _version_detail(row: sqlite3.Row) -> dict[str, Any]:
    summary = _version_summary(row)
    try:
        summary["profile"] = json.loads(row["profile_json"] or "{}")
    except json.JSONDecodeError:
        summary["profile"] = {}
    return summary


def create_dataset_shell(
    conn: sqlite3.Connection,
    name: str,
    *,
    description: str = "",
    batch: str = "",
    collected_at: str = "",
    storage_location: str = "",
    is_offline: bool = False,
    source: str = "",
    license: str = "",
    storage_kind: str = "local",
) -> int:
    now = _now()
    cursor = conn.execute(
        "INSERT INTO datasets(name, description, batch, collected_at, storage_location, "
        "is_offline, source, license, storage_kind, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name,
            description,
            batch,
            collected_at,
            storage_location,
            1 if is_offline else 0,
            source,
            license,
            storage_kind or "local",
            now,
            now,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def delete_dataset(conn: sqlite3.Connection, dataset_id: int) -> bool:
    cursor = conn.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
    conn.commit()
    return cursor.rowcount > 0


def add_version(
    conn: sqlite3.Connection,
    dataset_id: int,
    *,
    filename: str,
    stored_path: str,
    format: str,
    sha256: str,
    size_bytes: int,
    rows: int,
    cols: int,
    profile: dict[str, Any],
    source: str = "upload",
    note: str = "",
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT COALESCE(MAX(version_no), 0) AS max_no FROM dataset_versions WHERE dataset_id=?",
        (dataset_id,),
    ).fetchone()
    version_no = int(row["max_no"]) + 1
    now = _now()
    cursor = conn.execute(
        "INSERT INTO dataset_versions(dataset_id, version_no, filename, stored_path, format, "
        "sha256, size_bytes, rows, cols, profile_json, source, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            dataset_id,
            version_no,
            filename,
            stored_path,
            format,
            sha256,
            size_bytes,
            rows,
            cols,
            json.dumps(profile, ensure_ascii=False),
            source,
            note,
            now,
        ),
    )
    conn.execute("UPDATE datasets SET updated_at=? WHERE id=?", (now, dataset_id))
    conn.commit()
    version = conn.execute(
        "SELECT * FROM dataset_versions WHERE id=?", (cursor.lastrowid,)
    ).fetchone()
    return _version_detail(version)


def list_versions(conn: sqlite3.Connection, dataset_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM dataset_versions WHERE dataset_id=? ORDER BY version_no DESC",
        (dataset_id,),
    ).fetchall()
    return [_version_summary(row) for row in rows]


def get_version(
    conn: sqlite3.Connection, dataset_id: int, version_id: int | None = None
) -> dict[str, Any] | None:
    if version_id is None:
        row = conn.execute(
            "SELECT * FROM dataset_versions WHERE dataset_id=? "
            "ORDER BY version_no DESC LIMIT 1",
            (dataset_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM dataset_versions WHERE dataset_id=? AND id=?",
            (dataset_id, version_id),
        ).fetchone()
    return _version_detail(row) if row is not None else None


def _dataset_meta(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "description": row["description"],
        "batch": row["batch"],
        "collected_at": row["collected_at"],
        "storage_location": row["storage_location"],
        "is_offline": bool(row["is_offline"]),
        "source": row["source"] if "source" in row.keys() else "",
        "license": row["license"] if "license" in row.keys() else "",
        "storage_kind": row["storage_kind"] if "storage_kind" in row.keys() else "local",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_datasets(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM datasets ORDER BY updated_at DESC, id DESC").fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = _dataset_meta(row)
        versions = conn.execute(
            "SELECT * FROM dataset_versions WHERE dataset_id=? ORDER BY version_no DESC",
            (row["id"],),
        ).fetchall()
        item["version_count"] = len(versions)
        item["current"] = _version_detail(versions[0]) if versions else None
        if item["current"] is not None:
            item["current"].pop("profile", None)
        items.append(item)
    return items


def get_dataset(conn: sqlite3.Connection, dataset_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if row is None:
        return None
    item = _dataset_meta(row)
    versions = conn.execute(
        "SELECT * FROM dataset_versions WHERE dataset_id=? ORDER BY version_no DESC",
        (dataset_id,),
    ).fetchall()
    item["version_count"] = len(versions)
    item["versions"] = [_version_summary(version) for version in versions]
    return item


def update_metadata(
    conn: sqlite3.Connection, dataset_id: int, fields: dict[str, Any]
) -> dict[str, Any] | None:
    allowed = {
        "name": str,
        "description": str,
        "batch": str,
        "collected_at": str,
        "storage_location": str,
        "is_offline": bool,
        "source": str,
        "license": str,
        "storage_kind": str,
    }
    updates: list[str] = []
    values: list[Any] = []
    for key, caster in allowed.items():
        if key not in fields or fields[key] is None:
            continue
        value = fields[key]
        if caster is bool:
            values.append(1 if bool(value) else 0)
        else:
            values.append(str(value))
        updates.append(f"{key}=?")
    if updates:
        updates.append("updated_at=?")
        values.append(_now())
        values.append(dataset_id)
        conn.execute(f"UPDATE datasets SET {', '.join(updates)} WHERE id=?", values)
        conn.commit()
    return get_dataset(conn, dataset_id)


def get_stored_path(conn: sqlite3.Connection, version_id: int) -> str | None:
    row = conn.execute(
        "SELECT stored_path FROM dataset_versions WHERE id=?", (version_id,)
    ).fetchone()
    return str(row["stored_path"]) if row is not None else None


def dataset_stats(conn: sqlite3.Connection) -> dict[str, int]:
    datasets = int(conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0])
    versions = int(conn.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0])
    offline = int(conn.execute("SELECT COUNT(*) FROM datasets WHERE is_offline=1").fetchone()[0])
    return {"datasets": datasets, "versions": versions, "offline": offline}