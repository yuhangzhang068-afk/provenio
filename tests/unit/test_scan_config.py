"""显式扫描根配置与外置卷离线处理测试（合成目录）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.registry.migrations import init_db
from provenio.registry.scan_config import load_scan_config, scan_configured_roots


@pytest.fixture()
def conn(tmp_path: Path):
    db = init_db(tmp_path / "registry.db")
    yield db
    db.close()


def _write_config(path: Path, roots: list[dict], project: str = "demo") -> Path:
    lines = [f"project: {project}", "roots:"]
    for root in roots:
        lines.append(f"  - path: {root['path']}")
        for key in ("volume_uuid", "mount_hint"):
            if root.get(key):
                lines.append(f"    {key}: {root[key]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.mark.unit
def test_load_scan_config_parses_roots(tmp_path: Path) -> None:
    config = _write_config(
        tmp_path / "roots.yaml",
        [{"path": "/Volumes/fake/data", "volume_uuid": "fake-vol", "mount_hint": "/Volumes/fake"}],
    )
    default_project, specs = load_scan_config(config)
    assert default_project == "demo"
    assert len(specs) == 1
    assert specs[0].path == "/Volumes/fake/data"
    assert specs[0].volume_uuid == "fake-vol"
    assert specs[0].mount_hint == "/Volumes/fake"
    assert specs[0].project == "demo"


@pytest.mark.unit
def test_offline_volume_is_marked_offline_and_assets_are_kept(conn, tmp_path: Path) -> None:
    volume = tmp_path / "volume"
    volume.mkdir()
    (volume / "result.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    config = _write_config(
        tmp_path / "roots.yaml",
        [{"path": str(volume), "volume_uuid": "fake-vol", "mount_hint": str(tmp_path)}],
    )

    first = scan_configured_roots(conn, config)
    assert first["roots"][0]["state"] == "在线"
    assert first["roots"][0]["stats"]["new"] == 1
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 1

    volume.rename(tmp_path / "unplugged")
    second = scan_configured_roots(conn, config)
    assert second["roots"][0]["state"] == "离线"
    assert second["roots"][0]["offline"] is True
    assert second["roots"][0]["stats"]["removed"] == 0
    row = conn.execute("SELECT exists_flag FROM assets").fetchone()
    assert row[0] == 1
    offline = conn.execute(
        "SELECT asset_id, rel_path, state FROM v_offline_assets ORDER BY asset_id"
    ).fetchall()
    assert len(offline) == 1
    assert offline[0]["rel_path"] == "result.csv"
    assert offline[0]["state"] == "离线"
    root_row = conn.execute("SELECT online, volume_uuid FROM scan_roots").fetchone()
    assert root_row["online"] == 0
    assert root_row["volume_uuid"] == "fake-vol"


@pytest.mark.unit
def test_invalid_config_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("- 1\n- 2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_scan_config(bad)
    missing = tmp_path / "missing.yaml"
    missing.write_text("roots:\n  - volume_uuid: x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_scan_config(missing)


def _write_mode_config(path: Path, roots: list[dict], project: str = "demo") -> Path:
    lines = [f"project: {project}", "roots:"]
    for root in roots:
        lines.append(f"  - path: {root['path']}")
        lines.append(f"    mode: {root.get('mode', 'hot')}")
        for key in ("volume_uuid", "mount_hint"):
            if root.get(key):
                lines.append(f"    {key}: {root[key]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.mark.unit
def test_cold_root_is_skipped_by_default_and_scanned_when_forced(conn, tmp_path: Path) -> None:
    volume = tmp_path / "volume"
    volume.mkdir()
    (volume / "cold.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    config = _write_mode_config(
        tmp_path / "roots.yaml",
        [{"path": str(volume), "mode": "cold", "volume_uuid": "fake-vol"}],
    )

    first = scan_configured_roots(conn, config)
    assert first["cold"]["scanned"] == 1
    assert first["cold"]["skipped"] == 0
    assert first["roots"][0]["reason"] == "首次登记"
    assert first["cold"]["elapsed_s"] > 0
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 1

    second = scan_configured_roots(conn, config)
    assert second["cold"]["scanned"] == 0
    assert second["cold"]["skipped"] == 1
    assert second["roots"][0]["action"] == "skip"
    assert second["roots"][0]["state"] == "在线（未扫描）"
    assert second["cold"]["elapsed_s"] <= first["cold"]["elapsed_s"]

    forced = scan_configured_roots(conn, config, force_cold=True)
    assert forced["cold"]["scanned"] == 1
    assert forced["roots"][0]["reason"] == "手动触发"
    assert forced["roots"][0]["stats"]["unchanged"] == 1


@pytest.mark.unit
def test_cold_root_scans_again_after_volume_remount(conn, tmp_path: Path) -> None:
    volume = tmp_path / "volume"
    volume.mkdir()
    (volume / "cold.csv").write_text("a,b\n", encoding="utf-8")
    config = _write_mode_config(
        tmp_path / "roots.yaml",
        [{"path": str(volume), "mode": "cold", "volume_uuid": "fake-vol"}],
    )
    scan_configured_roots(conn, config)
    conn.execute("UPDATE scan_roots SET device_id='dev-old'")
    conn.commit()

    result = scan_configured_roots(conn, config)
    assert result["cold"]["scanned"] == 1
    assert result["roots"][0]["reason"] == "检测到卷重新挂载"


@pytest.mark.unit
def test_hot_and_cold_timings_are_reported_separately(conn, tmp_path: Path) -> None:
    hot = tmp_path / "workspace"
    hot.mkdir()
    (hot / "note.md").write_text("热目录", encoding="utf-8")
    cold = tmp_path / "volume"
    cold.mkdir()
    (cold / "cold.csv").write_text("a,b\n", encoding="utf-8")
    config = _write_mode_config(
        tmp_path / "roots.yaml",
        [
            {"path": str(hot), "mode": "hot"},
            {"path": str(cold), "mode": "cold", "volume_uuid": "fake-vol"},
        ],
    )

    result = scan_configured_roots(conn, config)
    assert result["hot"]["scanned"] == 1
    assert result["cold"]["scanned"] == 1
    assert result["hot"]["elapsed_s"] >= 0
    assert result["cold"]["elapsed_s"] >= 0
    assert result["elapsed_s"] >= result["hot"]["elapsed_s"]

    second = scan_configured_roots(conn, config)
    assert second["hot"]["scanned"] == 1
    assert second["cold"]["skipped"] == 1
    assert second["cold"]["elapsed_s"] <= second["hot"]["elapsed_s"]
