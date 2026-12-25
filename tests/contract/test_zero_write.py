"""T1.11 零写入与只读目录契约测试（合成目录）。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from provenio.registry.migrations import init_db
from provenio.registry.scanner import scan_root
from provenio.registry.snapshot import diff_snapshots, snapshot_tree


@pytest.mark.contract
def test_scan_causes_zero_changes_in_snapshot(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    (root / "scripts").mkdir(parents=True)
    (root / "tables").mkdir()
    (root / "scripts" / "run.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "tables" / "x.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (root / "notes.md").write_text("# 标题\n内容\n", encoding="utf-8")
    (root / ".studioignore").write_text("*.tmp\n", encoding="utf-8")
    (root / "drop.tmp").write_text("ignored", encoding="utf-8")

    before = snapshot_tree(root)
    db = init_db(tmp_path / "registry.db")
    stats = scan_root(db, root, project_name="demo")
    assert stats.new >= 3
    after = snapshot_tree(root)
    assert diff_snapshots(before, after) == {"added": [], "removed": [], "changed": []}
    db.close()


@pytest.mark.contract
def test_scan_succeeds_on_read_only_directory(tmp_path: Path) -> None:
    root = tmp_path / "readonly_workspace"
    sub = root / "nested"
    sub.mkdir(parents=True)
    file_path = sub / "result.md"
    file_path.write_text("# 只读目录\n内容\n", encoding="utf-8")
    os.chmod(file_path, 0o444)
    os.chmod(sub, 0o555)
    os.chmod(root, 0o555)
    db = init_db(tmp_path / "registry.db")
    try:
        before = snapshot_tree(root)
        stats = scan_root(db, root, project_name="demo")
        assert stats.offline is False
        assert stats.new == 1
        assert stats.total_files == 1
        after = snapshot_tree(root)
        assert diff_snapshots(before, after) == {"added": [], "removed": [], "changed": []}
    finally:
        os.chmod(root, 0o755)
        os.chmod(sub, 0o755)
        os.chmod(file_path, 0o644)
        db.close()
