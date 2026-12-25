"""T1.3 扫描器测试（合成目录）。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from provenio.registry.ignore import IgnoreRules
from provenio.registry.migrations import init_db
from provenio.registry.scanner import classify, scan_root


@pytest.fixture()
def conn(tmp_path: Path):
    db = init_db(tmp_path / "registry.db")
    yield db
    db.close()


@pytest.mark.unit
def test_classify_common_extensions() -> None:
    assert classify("scripts/run.py") == "script"
    assert classify("tables/counts.xlsx") == "table"
    assert classify("figs/umap.png") == "figure"
    assert classify("notes/Readme.md") == "doc"
    assert classify("reports/index.html") == "report"
    assert classify("raw/sample_R1.fastq.gz") == "raw"
    assert classify("something.bin") == "other"


@pytest.mark.unit
def test_ignore_defaults_studioignore_and_negation() -> None:
    rules = IgnoreRules.from_root(Path("/nonexistent-root-for-test"), defaults=True)
    rules.add_pattern("*.tmp")
    rules.add_pattern("!keep.tmp")
    rules.add_pattern("generated/")
    assert rules.is_ignored(".git/config")
    assert rules.is_ignored("node_modules/pkg/index.js")
    assert rules.is_ignored("src/__pycache__/x.pyc")
    assert rules.is_ignored("include/eigen.hpp")
    assert rules.is_ignored("scratch/a.tmp")
    assert not rules.is_ignored("scratch/keep.tmp")
    assert rules.is_ignored("generated", is_dir=True)
    assert not rules.is_ignored("src/generated.py")


@pytest.mark.unit
def test_scan_indexes_files_with_fingerprints_and_sha(conn, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.js").write_text("x", encoding="utf-8")
    (root / "include").mkdir()
    (root / "include" / "eigen.hpp").write_text("// hpp", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "run.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "tables").mkdir()
    (root / "tables" / "counts.csv").write_text("gene,n\nA,1\n", encoding="utf-8")
    (root / "raw").mkdir()
    (root / "raw" / "sample_R1.fastq").write_text("@r1\nACGT\n+\nIIII\n", encoding="utf-8")
    (root / ".studioignore").write_text("*.tmp\nmerge/\n", encoding="utf-8")
    (root / "scratch.tmp").write_text("temp", encoding="utf-8")
    (root / "merge").mkdir()
    (root / "merge" / "out.txt").write_text("ignored dir", encoding="utf-8")

    stats = scan_root(conn, root, project_name="demo")
    assert stats.total_files == 3
    assert stats.new == 3
    assert stats.ignored >= 4
    rows = {r["rel_path"]: r for r in conn.execute("SELECT * FROM assets").fetchall()}
    assert set(rows) == {"scripts/run.py", "tables/counts.csv", "raw/sample_R1.fastq"}
    assert rows["scripts/run.py"]["kind"] == "script"
    assert rows["scripts/run.py"]["fingerprint"].startswith("a4:")
    assert len(rows["scripts/run.py"]["sha256"]) == 64
    assert rows["tables/counts.csv"]["sha256"] is not None
    assert rows["raw/sample_R1.fastq"]["kind"] == "raw"
    assert rows["raw/sample_R1.fastq"]["sha256"] is None
    assert rows["raw/sample_R1.fastq"]["fingerprint"].startswith("a4:")


@pytest.mark.unit
def test_incremental_scan_only_updates_changed_files(conn, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    f1 = root / "a.py"
    f2 = root / "b.md"
    f1.write_text("x = 1\n", encoding="utf-8")
    f2.write_text("# title\n", encoding="utf-8")

    first = scan_root(conn, root, project_name="demo")
    assert (first.new, first.changed, first.unchanged) == (2, 0, 0)
    second = scan_root(conn, root, project_name="demo")
    assert (second.new, second.changed, second.unchanged) == (0, 0, 2)

    f1.write_text("x = 2\n# changed\n", encoding="utf-8")
    third = scan_root(conn, root, project_name="demo")
    assert (third.new, third.changed, third.unchanged, third.removed) == (0, 1, 1, 0)

    f2.unlink()
    fourth = scan_root(conn, root, project_name="demo")
    assert fourth.removed == 1
    flag = conn.execute("SELECT exists_flag FROM assets WHERE rel_path='b.md'").fetchone()[0]
    assert flag == 0

    f2.write_text("# back\n", encoding="utf-8")
    fifth = scan_root(conn, root, project_name="demo")
    assert fifth.changed == 1
    flag = conn.execute("SELECT exists_flag FROM assets WHERE rel_path='b.md'").fetchone()[0]
    assert flag == 1


@pytest.mark.unit
def test_forbidden_content_directory_is_not_read(conn, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    secret_dir = root / "01_原始数据入口"
    secret_dir.mkdir(parents=True)
    secret = secret_dir / "subject_001.fastq"
    secret.write_text("@read\nACGT\n+\nIIII\n", encoding="utf-8")
    os.chmod(secret, 0)
    try:
        stats = scan_root(conn, root, project_name="demo")
        assert stats.new == 1
        assert stats.content_forbidden_files == 1
        row = conn.execute("SELECT * FROM assets").fetchone()
        assert row["fingerprint"].startswith("meta:")
        assert row["sha256"] is None
    finally:
        os.chmod(secret, 0o600)


@pytest.mark.unit
def test_offline_root_does_not_mark_assets_missing(conn, tmp_path: Path) -> None:
    root = tmp_path / "volume"
    root.mkdir()
    (root / "result.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    scan_root(conn, root, project_name="demo")
    unplugged = tmp_path / "unplugged"
    root.rename(unplugged)

    stats = scan_root(conn, root, project_name="demo")
    assert stats.offline is True
    assert stats.removed == 0
    assert conn.execute("SELECT exists_flag FROM assets").fetchone()[0] == 1
    vol = conn.execute("SELECT online FROM scan_roots").fetchone()
    assert vol[0] == 0


@pytest.mark.unit
def test_appledouble_and_ds_store_are_ignored(conn, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    (root / "data").mkdir(parents=True)
    (root / "data" / "._sample.fastq").write_text("apple double", encoding="utf-8")
    (root / ".DS_Store").write_text("finder", encoding="utf-8")
    (root / "data" / ".DS_Store").write_text("finder", encoding="utf-8")
    (root / "data" / "real.md").write_text("真实文件", encoding="utf-8")

    stats = scan_root(conn, root, project_name="demo")
    assert stats.total_files == 1
    assert stats.ignored >= 3
    rels = [row[0] for row in conn.execute("SELECT rel_path FROM assets")]
    assert rels == ["data/real.md"]


@pytest.mark.unit
def test_forbidden_root_name_is_not_read_even_as_explicit_root(conn, tmp_path: Path) -> None:
    volume = tmp_path / "volume"
    secret_dir = volume / "01_原始数据入口"
    secret_dir.mkdir(parents=True)
    (secret_dir / "subject_001.fastq").write_text("@read\nACGT\n", encoding="utf-8")

    stats = scan_root(conn, secret_dir, project_name="demo")
    assert stats.total_files == 1
    assert stats.content_forbidden_files == 1
    row = conn.execute("SELECT * FROM assets").fetchone()
    assert row["fingerprint"].startswith("meta:")
    assert row["sha256"] is None
