"""T1.3a 多卷支持测试（合成目录）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.registry.migrations import init_db
from provenio.registry.volumes import (
    add_root_remap,
    detect_volume,
    list_volumes,
    refresh_online_status,
    register_scan_root,
    resolve_path,
)


@pytest.fixture()
def conn(tmp_path: Path):
    db = init_db(tmp_path / "registry.db")
    project_id = db.execute(
        "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-01-01T00:00:00Z')"
    ).lastrowid
    db.commit()
    yield db, int(project_id)
    db.close()


@pytest.mark.unit
def test_register_scan_root_records_volume_identity(conn, tmp_path: Path) -> None:
    db, pid = conn
    root = tmp_path / "volume_a"
    root.mkdir()
    root_id = register_scan_root(db, pid, root, volume_uuid="VOL-A", mount_hint="/mnt/a")
    row = db.execute("SELECT * FROM scan_roots WHERE id=?", (root_id,)).fetchone()
    assert row["volume_uuid"] == "VOL-A"
    assert row["mount_hint"] == "/mnt/a"
    assert row["online"] == 1
    vols = list_volumes(db, pid)
    assert vols[0]["state"] == "在线"


@pytest.mark.unit
def test_offline_volume_is_marked_offline_not_missing(conn, tmp_path: Path) -> None:
    db, pid = conn
    root = tmp_path / "external_disk"
    root.mkdir()
    (root / "result.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    root_id = register_scan_root(db, pid, root, volume_uuid="VOL-EXT")
    db.execute(
        "INSERT INTO assets(project_id, path, rel_path, kind, size, mtime, mtime_ns, "
        "first_seen, last_seen, exists_flag) "
        "VALUES (?, ?, 'result.csv', 'table', 8, 0, 0, 't', 't', 1)",
        (pid, str(root / "result.csv")),
    )
    db.commit()

    root.rename(tmp_path / "unplugged")
    assert refresh_online_status(db, root_id) is False
    vols = list_volumes(db, pid)
    assert vols[0]["online"] == 0
    assert vols[0]["state"] == "离线"
    exists_marks = [r[0] for r in db.execute("SELECT exists_flag FROM assets").fetchall()]
    assert exists_marks == [1]


@pytest.mark.unit
def test_root_remap_rewrites_scan_roots_and_assets(conn, tmp_path: Path) -> None:
    db, pid = conn
    old = tmp_path / "old_place"
    old.mkdir()
    scan_root_id = register_scan_root(db, pid, old, volume_uuid="VOL-1")
    asset_path = old / "tables" / "n.csv"
    db.execute(
        "INSERT INTO assets(project_id, path, rel_path, kind, size, mtime, mtime_ns, "
        "first_seen, last_seen, exists_flag) "
        "VALUES (?, ?, 'tables/n.csv', 'table', 1, 0, 0, 't', 't', 1)",
        (pid, str(asset_path)),
    )
    db.commit()

    new = tmp_path / "new_ssd"
    new.mkdir()
    add_root_remap(db, old, new, confirmed_at="2026-12-15T00:00:00Z")
    root_row = db.execute(
        "SELECT path, online FROM scan_roots WHERE id=?", (scan_root_id,)
    ).fetchone()
    assert root_row["path"] == str(new)
    assert root_row["online"] == 1
    asset_row = db.execute("SELECT path FROM assets").fetchone()
    assert asset_row["path"] == str(new / "tables" / "n.csv")
    assert resolve_path(db, asset_path) == str(new / "tables" / "n.csv")
    remap = db.execute("SELECT old_root, new_root FROM root_remaps").fetchone()
    assert remap["old_root"] == str(old)
    assert remap["new_root"] == str(new)


@pytest.mark.unit
def test_detect_volume_for_missing_path_returns_none(tmp_path: Path) -> None:
    assert detect_volume(tmp_path / "does-not-exist") == (None, None)
    root = tmp_path / "exists"
    root.mkdir()
    uuid, mount = detect_volume(root)
    assert uuid is not None and uuid.startswith("dev-")
    assert mount
