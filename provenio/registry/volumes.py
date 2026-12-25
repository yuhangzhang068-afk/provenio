"""多卷支持：扫描根的卷标识、挂载点、离线判定与路径重映射。

离线卷只标记 scan_roots.online=0，不把该卷下的资产标为丢失（exists_flag 保持原值）。
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from provenio.registry.migrations import init_db  # noqa: F401  （供调用方方便导入）


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _normalize(path: str | Path) -> str:
    return str(Path(path).expanduser().resolve(strict=False))


def _mount_point(path: Path) -> str:
    current = path if path.is_dir() else path.parent
    while current.parent != current and not os.path.ismount(current):
        current = current.parent
    return str(current)


def detect_volume(path: str | Path) -> tuple[str | None, str | None]:
    """返回 (volume_uuid, mount_hint)；目录不存在时返回 (None, None)。"""
    root = Path(path).expanduser().resolve(strict=False)
    if not root.exists():
        return None, None
    try:
        st = root.stat()
        return f"dev-{st.st_dev}", _mount_point(root)
    except OSError:
        return None, None


def register_scan_root(
    conn: sqlite3.Connection,
    project_id: int,
    path: str | Path,
    ignore_globs: list[str] | None = None,
    volume_uuid: str | None = None,
    mount_hint: str | None = None,
    online: bool | None = None,
    device_id: str | None = None,
) -> int:
    """登记（或更新）扫描根，返回 scan_roots.id。

    `volume_uuid` 是卷的业务标识；`device_id` 记录挂载设备标识，用于检测卷是否重新挂载。
    """
    root = Path(_normalize(path))
    is_online = (root.exists() and root.is_dir()) if online is None else online
    detected_uuid, detected_mount = detect_volume(root) if root.exists() else (None, None)
    uuid = volume_uuid or detected_uuid
    hint = mount_hint or detected_mount or str(root.parent)
    device = device_id or detected_uuid
    ignore_json = json.dumps(ignore_globs or [], ensure_ascii=False)
    row = conn.execute(
        "SELECT id, volume_uuid, mount_hint, device_id FROM scan_roots "
        "WHERE project_id=? AND path=?",
        (project_id, str(root)),
    ).fetchone()
    if row is None:
        cur = conn.execute(
            "INSERT INTO scan_roots(project_id, path, ignore_globs, "
            "volume_uuid, mount_hint, online, device_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, str(root), ignore_json, uuid, hint, int(is_online), device),
        )
        conn.commit()
        return int(cur.lastrowid)
    keep_uuid = uuid or row["volume_uuid"]
    keep_hint = mount_hint or detected_mount or row["mount_hint"]
    keep_device = device or row["device_id"]
    conn.execute(
        "UPDATE scan_roots SET ignore_globs=?, volume_uuid=?, mount_hint=?, online=?, "
        "device_id=? WHERE id=?",
        (ignore_json, keep_uuid, keep_hint, int(is_online), keep_device, row["id"]),
    )
    conn.commit()
    return int(row["id"])


def refresh_online_status(conn: sqlite3.Connection, scan_root_id: int) -> bool:
    """检查扫描根当前是否可访问，更新 online 值并返回。"""
    row = conn.execute("SELECT path FROM scan_roots WHERE id=?", (scan_root_id,)).fetchone()
    if row is None:
        raise KeyError(f"scan_root 不存在: {scan_root_id}")
    root = Path(row["path"])
    online = root.exists() and root.is_dir()
    conn.execute(
        "UPDATE scan_roots SET online=? WHERE id=?", (int(online), scan_root_id)
    )
    conn.commit()
    return online


def add_root_remap(
    conn: sqlite3.Connection,
    old_root: str | Path,
    new_root: str | Path,
    confirmed_at: str | None = None,
) -> int:
    """登记旧根→新根映射，并把匹配前缀的 scan_roots 与 assets 路径改写到新根。"""
    old = _normalize(old_root).rstrip(os.sep)
    new = _normalize(new_root).rstrip(os.sep)
    ts = confirmed_at or _now()
    cur = conn.execute(
        "INSERT INTO root_remaps(old_root, new_root, confirmed_at) VALUES (?, ?, ?)",
        (old, new, ts),
    )
    conn.execute(
        "UPDATE scan_roots SET path=?, online=1 WHERE path=? OR path LIKE ?",
        (new, old, old + os.sep + "%"),
    )
    rows = conn.execute(
        "SELECT id, path FROM assets WHERE path=? OR path LIKE ?",
        (old, old + os.sep + "%"),
    ).fetchall()
    for row in rows:
        new_path = new + row["path"][len(old) :]
        conn.execute("UPDATE assets SET path=? WHERE id=?", (new_path, row["id"]))
    conn.commit()
    return int(cur.lastrowid)


def resolve_path(conn: sqlite3.Connection, path: str | Path) -> str:
    """按最新 root_remaps 解析路径；没有匹配原样返回。"""
    current = _normalize(path)
    rows = conn.execute(
        "SELECT old_root, new_root FROM root_remaps ORDER BY id DESC"
    ).fetchall()
    for row in rows:
        old = row["old_root"]
        if current == old:
            return row["new_root"]
        if current.startswith(old + os.sep):
            return row["new_root"] + current[len(old) :]
    return current


def list_volumes(conn: sqlite3.Connection, project_id: int | None = None) -> list[dict]:
    """列出扫描根卷状态：online=0 时界面与状态查询应显示“离线”。"""
    sql = (
        "SELECT id, project_id, path, volume_uuid, mount_hint, online, last_scan_at "
        "FROM scan_roots"
    )
    params: tuple = ()
    if project_id is not None:
        sql += " WHERE project_id=?"
        params = (project_id,)
    rows = conn.execute(sql + " ORDER BY id", params).fetchall()
    return [
        {
            "id": row["id"],
            "project_id": row["project_id"],
            "path": row["path"],
            "volume_uuid": row["volume_uuid"],
            "mount_hint": row["mount_hint"],
            "online": bool(row["online"]),
            "state": "在线" if row["online"] else "离线",
            "last_scan_at": row["last_scan_at"],
        }
        for row in rows
    ]
