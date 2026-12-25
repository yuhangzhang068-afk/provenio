"""T1.2 数据模型迁移测试（合成数据）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from provenio.registry.migrations import (
    MIGRATION_1,
    MIGRATION_2,
    MigrationRefused,
    connect,
    downgrade,
    init_db,
    migrate,
)


@pytest.mark.unit
def test_migration_creates_required_tables(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
    }
    required = {
        "projects",
        "scan_roots",
        "root_remaps",
        "assets",
        "cards",
        "links",
        "card_assets",
        "families",
        "family_proposals",
        "ledger_refs",
        "inbox",
        "card_numbers",
        "docs_fts",
        "docs_bigram",
        "schema_migrations",
        "paper",
        "passage",
        "note",
        "claim",
        "claim_support",
        "passage_fts",
        "manuscripts",
        "manuscript_claims",
        "claim_candidates",
        "claim_files",
        "binding_events",
        "datasets",
        "dataset_versions",
        "analysis_runs",
        "figures",
        "audit_log",
        "reports",
        "run_checks",
        "run_executions",
        "figure_revisions",
        "execution_environments",
        "decision_ledger",
        "citation_checks",
    }
    assert required <= names
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations")]
    assert versions == list(range(1, 23))
    views = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    assert {
        "v_recent_changes",
        "v_unclaimed_cards",
        "v_version_families",
        "v_library_papers",
        "v_library_claims",
        "v_library_reading_list",
        "v_offline_assets",
    } <= views


@pytest.mark.unit
def test_migration_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    conn = init_db(db)
    assert migrate(conn) == []
    conn.close()
    conn2 = init_db(db)
    assert migrate(conn2) == []
    assert conn2.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 22


@pytest.mark.unit
def test_migration_downgrade_and_upgrade(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    assert downgrade(conn, 2) == list(range(22, 2, -1))
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations")]
    assert versions == [1, 2]
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "paper" not in tables
    assert "passage_fts" not in tables
    assert migrate(conn) == list(range(3, 23))
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations")]
    assert versions == list(range(1, 23))
    assert "paper" in {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


@pytest.mark.unit
def test_downgrade_refuses_when_literature_data_exists(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = conn.execute("INSERT INTO projects(name, created_at) VALUES ('demo', 't')").lastrowid
    card_id = conn.execute(
        "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
        "VALUES (?, 'paper', '虚构论文一', 't', 't')",
        (pid,),
    ).lastrowid
    conn.execute(
        "INSERT INTO paper(card_id, title, notice_status) VALUES (?, '虚构论文一', 'unchecked')",
        (card_id,),
    )
    conn.commit()
    with pytest.raises(MigrationRefused):
        downgrade(conn, 2)
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations")]
    assert versions == list(range(1, 23))
    assert conn.execute("SELECT COUNT(*) FROM paper").fetchone()[0] == 1


@pytest.mark.unit
def test_v2_database_upgrades_to_v3_keeping_cards_and_fts(tmp_path: Path) -> None:
    conn = connect(tmp_path / "registry.db")
    conn.executescript(MIGRATION_1)
    conn.executescript(MIGRATION_2)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (1, 't'), (2, 't')")
    pid = conn.execute("INSERT INTO projects(name, created_at) VALUES ('demo', 't')").lastrowid
    card_id = conn.execute(
        "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
        "VALUES (?, 'result', '旧卡片', 't', 't')",
        (pid,),
    ).lastrowid
    conn.execute(
        "INSERT INTO docs_fts(rowid, title, summary, body_trigram) VALUES (?, ?, '', ?)",
        (card_id, "旧卡片", "旧卡片正文"),
    )
    conn.commit()
    assert migrate(conn) == list(range(3, 23))
    assert conn.execute("SELECT title FROM cards WHERE id=?", (card_id,)).fetchone()[0] == "旧卡片"
    assert (
        conn.execute("SELECT rowid FROM docs_fts WHERE docs_fts MATCH '旧卡片'").fetchone()[0]
        == card_id
    )
    conn.execute(
        "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
        "VALUES (?, 'paper', '新文献卡', 't', 't')",
        (pid,),
    )


@pytest.mark.unit
def test_fts5_trigram_and_bigram_behave_differently(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    conn.execute(
        "INSERT INTO docs_fts(rowid, title, summary, body_trigram) VALUES (1, ?, ?, ?)",
        ("叶片报告", "摘要", "叶片代谢组有机酸比值"),
    )
    conn.execute(
        "INSERT INTO docs_bigram(rowid, title, summary, body_bigram) VALUES (1, ?, ?, ?)",
        ("叶片报告", "摘要", "叶片 片代 代谢 谢组 组有 有机 机酸 酸比 比值"),
    )

    def rows(sql: str) -> list[int]:
        return [r[0] for r in conn.execute(sql).fetchall()]

    assert rows("SELECT rowid FROM docs_fts WHERE docs_fts MATCH '代谢组'") == [1]
    assert rows("SELECT rowid FROM docs_fts WHERE docs_fts MATCH '代谢'") == []
    assert rows("SELECT rowid FROM docs_bigram WHERE docs_bigram MATCH '代谢'") == [1]


@pytest.mark.unit
def test_foreign_keys_and_constraints(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
            "VALUES (999, 'result', '孤儿卡', 't', 't')"
        )
    conn.execute("INSERT INTO projects(name, created_at) VALUES ('demo', '2026-01-01T00:00:00Z')")
    pid = conn.execute("SELECT id FROM projects WHERE name='demo'").fetchone()[0]
    conn.execute(
        "INSERT INTO cards(project_id, kind, title, status, created_at, updated_at) "
        "VALUES (?, 'result', '有效卡', 'final', 't', 't')",
        (pid,),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO cards(project_id, kind, title, status, created_at, updated_at) "
            "VALUES (?, 'result', '坏状态', 'bogus', 't', 't')",
            (pid,),
        )


@pytest.mark.unit
def test_v4_downgrade_keeps_passages_and_reupgrade_rebuilds_index(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = conn.execute("INSERT INTO projects(name, created_at) VALUES ('demo', 't')").lastrowid
    card_id = conn.execute(
        "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
        "VALUES (?, 'paper', '虚构论文', 't', 't')",
        (pid,),
    ).lastrowid
    conn.execute("INSERT INTO paper(card_id, title) VALUES (?, '虚构论文')", (card_id,))
    conn.execute(
        "INSERT INTO passage(paper_id, page, char_start, char_end, text, text_sha256) "
        "VALUES (?, 1, 0, 12, 'synthetic microbiome text', 'sha')",
        (card_id,),
    )
    conn.commit()
    assert conn.execute(
        "SELECT rowid FROM passage_fts WHERE passage_fts MATCH '\"microbiome\"'"
    ).fetchall()

    assert downgrade(conn, 3) == list(range(22, 3, -1))
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
    }
    assert "passage_fts" not in names
    assert "v_library_reading_list" not in names
    assert "v_offline_assets" not in names
    assert conn.execute("SELECT COUNT(*) FROM passage").fetchone()[0] == 1

    assert migrate(conn) == [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]
    rows = conn.execute(
        "SELECT rowid FROM passage_fts WHERE passage_fts MATCH '\"microbiome\"'"
    ).fetchall()
    assert [int(r[0]) for r in rows] == [int(conn.execute("SELECT id FROM passage").fetchone()[0])]
