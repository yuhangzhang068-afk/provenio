"""TL1.1 文献库表结构与合成夹具测试。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from provenio.registry.migrations import init_db

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "library"


def load_fixture_papers() -> list[dict]:
    payload = json.loads((FIXTURE_DIR / "papers.json").read_text(encoding="utf-8"))
    return payload["papers"]


def seed_fixture(conn: sqlite3.Connection) -> tuple[int, dict[str, int]]:
    pid = conn.execute(
        "INSERT INTO projects(name, created_at) VALUES ('fictional-demo', '2026-12-15T00:00:00Z')"
    ).lastrowid
    card_ids: dict[str, int] = {}
    for paper in load_fixture_papers():
        card_id = conn.execute(
            "INSERT INTO cards(project_id, kind, title, summary, created_by, "
            "created_at, updated_at) VALUES (?, 'paper', ?, '', 'importer', 't', 't')",
            (pid, paper["title"]),
        ).lastrowid
        conn.execute(
            "INSERT INTO paper(card_id, doi, pmid, title, authors, year, venue, "
            "pdf_path, pdf_sha256, corpus, meta_source, meta_fetched_at, "
            "source_status_json, notice_status, notice_checked_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                card_id,
                paper["doi"],
                paper["pmid"],
                paper["title"],
                json.dumps(paper["authors"], ensure_ascii=False),
                paper["year"],
                paper["venue"],
                f"fictional/{paper['text_file']}",
                f"sha256-{paper['id']}",
                paper["corpus"],
                "fixture",
                "2026-12-15T00:00:00+00:00",
                json.dumps({"crossref": {"status": "ok"}}, ensure_ascii=False),
                paper["notice_status"],
                paper["notice_checked_at"],
            ),
        )
        card_ids[paper["id"]] = int(card_id)
    conn.commit()
    return int(pid), card_ids


@pytest.mark.unit
def test_fixture_has_three_fictional_papers_and_one_retracted() -> None:
    papers = load_fixture_papers()
    assert len(papers) == 3
    assert sum(1 for p in papers if p["retracted"]) == 1
    assert sum(1 for p in papers if p["notice_status"] == "retracted") == 1
    for paper in papers:
        text = (FIXTURE_DIR / paper["text_file"]).read_text(encoding="utf-8")
        assert "虚构" in text
        assert paper["title"].startswith("虚构论文")


@pytest.mark.unit
def test_paper_tables_views_and_cards(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    _, card_ids = seed_fixture(conn)
    rows = conn.execute(
        "SELECT title, notice_status, corpus FROM v_library_papers ORDER BY card_id"
    ).fetchall()
    assert len(rows) == 3
    assert [r["notice_status"] for r in rows] == ["none_found", "none_found", "retracted"]
    assert {r["corpus"] for r in rows} == {"public"}
    paper_id = card_ids["fake-001"]

    note_card = conn.execute(
        "INSERT INTO cards(project_id, kind, title, body, created_at, updated_at) "
        "VALUES (1, 'note', '阅读笔记', '合成笔记正文', 't', 't')"
    ).lastrowid
    conn.execute(
        "INSERT INTO note(card_id, paper_id, kind, body, created_by) "
        "VALUES (?, ?, 'summary', '合成笔记正文', 'importer')",
        (note_card, paper_id),
    )
    passage_id = conn.execute(
        "INSERT INTO passage(paper_id, section, page, char_start, char_end, text, text_sha256) "
        "VALUES (?, '摘要', 1, 0, 4, '虚构文本', 'sha-passage')",
        (paper_id,),
    ).lastrowid
    claim_id = conn.execute(
        "INSERT INTO claim(text, scope, status) VALUES ('合成断言', 'ledger', 'supported')"
    ).lastrowid
    conn.execute(
        "INSERT INTO claim_support(claim_id, passage_id, verdict, verified_by, verified_at) "
        "VALUES (?, ?, 'supported', 'author', '2026-12-15T00:00:00Z')",
        (claim_id, passage_id),
    )
    conn.commit()

    claim_rows = conn.execute(
        "SELECT claim_id, status, verdict, paper_id, page FROM v_library_claims"
    ).fetchall()
    assert len(claim_rows) == 1
    assert tuple(claim_rows[0]) == (claim_id, "supported", "supported", paper_id, 1)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.unit
def test_literature_constraints_and_doi_uniqueness(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid, card_ids = seed_fixture(conn)
    paper_id = card_ids["fake-001"]

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE paper SET corpus='shared' WHERE card_id=?", (paper_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE paper SET notice_status='safe' WHERE card_id=?", (paper_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
            "VALUES (?, 'bogus', '坏卡片', 't', 't')",
            (pid,),
        )

    dup_card = conn.execute(
        "INSERT INTO cards(project_id, kind, title, created_at, updated_at) "
        "VALUES (?, 'paper', '重复 DOI', 't', 't')",
        (pid,),
    ).lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO paper(card_id, doi, title, corpus) "
            "VALUES (?, '10.9999/provenio.fake.001', '重复 DOI', 'public')",
            (dup_card,),
        )
    conn.execute(
        "INSERT INTO paper(card_id, doi, title, corpus) "
        "VALUES (?, '10.9999/provenio.fake.001', '私有语料', 'private')",
        (dup_card,),
    )
    claim_id = conn.execute("INSERT INTO claim(text) VALUES ('断言')").lastrowid
    passage_id = conn.execute(
        "INSERT INTO passage(paper_id, text, text_sha256) VALUES (?, '文本', 'sha')",
        (paper_id,),
    ).lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO claim_support(claim_id, passage_id, verdict, verified_by, verified_at) "
            "VALUES (?, ?, 'maybe', 'author', 't')",
            (claim_id, passage_id),
        )


@pytest.mark.unit
def test_deleting_paper_card_cascades_literature_rows(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    _, card_ids = seed_fixture(conn)
    paper_id = card_ids["fake-003"]
    note_card = conn.execute(
        "INSERT INTO cards(project_id, kind, title, body, created_at, updated_at) "
        "VALUES (1, 'note', '撤稿笔记', '摘录', 't', 't')"
    ).lastrowid
    conn.execute(
        "INSERT INTO note(card_id, paper_id, kind, body) VALUES (?, ?, 'quote', '摘录')",
        (note_card, paper_id),
    )
    passage_id = conn.execute(
        "INSERT INTO passage(paper_id, text, text_sha256) VALUES (?, '原文', 'sha')",
        (paper_id,),
    ).lastrowid
    claim_id = conn.execute("INSERT INTO claim(text) VALUES ('断言')").lastrowid
    conn.execute(
        "INSERT INTO claim_support(claim_id, passage_id, verdict, verified_by, verified_at) "
        "VALUES (?, ?, 'unsupported', 'cross-review:fake', 't')",
        (claim_id, passage_id),
    )
    conn.commit()

    conn.execute("DELETE FROM cards WHERE id=?", (paper_id,))
    conn.commit()

    def count(sql: str, params: tuple) -> int:
        return int(conn.execute(sql, params).fetchone()[0])

    assert count("SELECT COUNT(*) FROM paper WHERE card_id=?", (paper_id,)) == 0
    assert count("SELECT COUNT(*) FROM passage WHERE id=?", (passage_id,)) == 0
    assert count("SELECT COUNT(*) FROM note WHERE paper_id=?", (paper_id,)) == 0
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM claim_support WHERE claim_id=?", (claim_id,)
        ).fetchone()[0]
        == 0
    )
    assert conn.execute("SELECT COUNT(*) FROM claim WHERE id=?", (claim_id,)).fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
