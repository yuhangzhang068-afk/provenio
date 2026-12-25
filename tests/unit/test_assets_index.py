"""B 类：资产文件名与相对路径进入检索，与卡片并列返回并展示路径。"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.registry.assets_index import (
    asset_bigram_text,
    asset_name,
    ensure_assets_index,
    search_assets,
)
from provenio.registry.migrations import init_db
from provenio.registry.repository import upsert_card
from provenio.registry.scanner import scan_root
from provenio.registry.search import search


@pytest.fixture()
def workspace(tmp_path: Path):
    root = tmp_path / "workspace"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "N-21_refit.py").write_text("print('refit')\n", encoding="utf-8")
    (root / "tables").mkdir()
    (root / "tables" / "小鼠16S汇总.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes" / "readme.md").write_text("说明\n", encoding="utf-8")
    return root


@pytest.mark.unit
def test_asset_names_and_bigram_text() -> None:
    assert asset_name("scripts/N-21_refit.py") == "N-21_refit.py"
    assert asset_name("readme.md") == "readme.md"
    assert "16" in asset_bigram_text("tables/小鼠16S汇总.csv")


@pytest.mark.unit
def test_assets_are_indexed_and_searchable_by_name_and_path(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', 't')"
        ).lastrowid
    )
    conn.commit()
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "scripts").mkdir()
    (root / "scripts" / "N-21_refit.py").write_text("print('refit')\n", encoding="utf-8")
    (root / "tables").mkdir()
    (root / "tables" / "小鼠16S汇总.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    stats = scan_root(conn, root, project_id=pid)
    assert stats.new == 2
    assert conn.execute("SELECT COUNT(*) FROM assets_fts").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM assets_bigram").fetchone()[0] == 2
    row = conn.execute("SELECT name FROM assets WHERE rel_path LIKE '%refit%'").fetchone()
    assert row["name"] == "N-21_refit.py"

    hits = search_assets(conn, "refit")
    assert hits and hits[0]["name"] == "N-21_refit.py"
    assert hits[0]["path"].endswith("N-21_refit.py")
    assert hits[0]["result_type"] == "file"

    by_path = search_assets(conn, "tables")
    assert any("tables/" in hit["rel_path"] for hit in by_path)

    three_char = search_assets(conn, "16S")
    assert three_char and three_char[0]["matched_table"] == "assets_fts"
    two_char = search_assets(conn, "汇总")
    assert two_char and two_char[0]["matched_table"] == "assets_bigram"
    assert search_assets(conn, "") == []


@pytest.mark.unit
def test_asset_results_are_returned_alongside_cards_without_changing_card_order(
    tmp_path: Path,
) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', 't')"
        ).lastrowid
    )
    conn.commit()
    for index, title in enumerate(["终稿甲", "终稿乙", "终稿丙"], start=1):
        upsert_card(
            conn,
            pid,
            kind="result",
            title=title,
            summary="代谢组报告",
            body="代谢组报告正文",
            status="final",
            created_by="importer",
            source_ref=f"test:{title}",
        )
        conn.execute(
            "UPDATE cards SET updated_at=? WHERE source_ref=?",
            (f"2026-12-1{index}T00:00:00+00:00", f"test:{title}"),
        )
    conn.commit()

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "scripts").mkdir()
    (root / "scripts" / "代谢脚本.py").write_text("print('x')\n", encoding="utf-8")
    scan_root(conn, root, project_id=pid)

    cards_only = [r for r in search(conn, "代谢组") if r.get("result_type") == "card"]
    assert len(cards_only) == 3
    assert all(r["score"] >= 0 for r in cards_only)

    results = search(conn, "代谢")
    card_rows = [r for r in results if r.get("result_type") == "card"]
    files = [r for r in results if r.get("result_type") == "file"]
    assert files
    assert files[0]["path"].endswith("代谢脚本.py")
    assert files[0]["rel_path"] == "scripts/代谢脚本.py"
    assert [r["card_id"] for r in card_rows] == [r["card_id"] for r in cards_only]
    scores = [r["score"] for r in card_rows]
    assert scores == sorted(scores, reverse=True)

    only_files = search(conn, "代谢脚本")
    assert only_files
    assert only_files[0]["result_type"] == "file"
    assert only_files[0]["path"]
    assert only_files[0]["snippet"] == ""


@pytest.mark.unit
def test_ensure_assets_index_backfills_existing_rows(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', 't')"
        ).lastrowid
    )
    conn.commit()
    conn.execute(
        "INSERT INTO assets(project_id, path, rel_path, kind, size, mtime, mtime_ns, "
        "fingerprint, first_seen, last_seen, exists_flag) "
        "VALUES (?, '/tmp/a/report.md', 'report.md', 'doc', 10, 1.0, 1, 'a4:x', 't', 't', 1)",
        (pid,),
    )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM assets_fts").fetchone()[0] == 0
    assert ensure_assets_index(conn) == 1
    assert ensure_assets_index(conn) == 0
    assert conn.execute("SELECT name FROM assets").fetchone()["name"] == "report.md"
    hits = search_assets(conn, "report")
    assert hits and hits[0]["rel_path"] == "report.md"
