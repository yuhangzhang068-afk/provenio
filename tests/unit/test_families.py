"""T1.5 版本族提议测试（合成命名）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.registry.families import (
    confirm_proposal,
    list_proposals,
    parse_version_name,
    propose_families,
    reject_proposal,
)
from provenio.registry.migrations import init_db
from provenio.registry.repository import upsert_card


@pytest.fixture()
def conn(tmp_path: Path):
    db = init_db(tmp_path / "registry.db")
    pid = db.execute(
        "INSERT INTO projects(name, created_at) VALUES ('demo', 't')"
    ).lastrowid
    db.commit()
    yield db, int(pid)
    db.close()


def _add_asset(db, pid: int, rel: str) -> None:
    db.execute(
        "INSERT INTO assets(project_id, path, rel_path, kind, size, mtime, mtime_ns, "
        "first_seen, last_seen, exists_flag) VALUES (?, ?, ?, 'doc', 1, 0, 0, 't', 't', 1)",
        (pid, f"/synthetic/{rel}", rel),
    )


@pytest.mark.unit
def test_parse_version_name_patterns() -> None:
    assert parse_version_name("LAB_NOTE_V17") == ("LAB_NOTE", 17, "lab_note")
    assert parse_version_name("report_V8") == ("report", 8, "version")
    assert parse_version_name("analysis_20261013") == ("analysis", 20261013, "date")
    assert parse_version_name("plain_name") is None


@pytest.mark.unit
def test_proposes_families_without_changing_card_status(conn) -> None:
    db, pid = conn
    for rel in (
        "LAB_NOTE_V17/a.md",
        "LAB_NOTE_V2/b.md",
        "LAB_NOTE_V8/c.md",
        "report_V2.md",
        "report_V8.md",
        "notes_20261013.md",
        "notes_20261211.md",
    ):
        _add_asset(db, pid, rel)
    card_id = upsert_card(
        db, pid, kind="report", title="LAB_NOTE_V17", summary="v17", status="draft",
        created_by="importer", source_ref="md:x.md",
    )
    db.commit()

    proposals = propose_families(db, pid)
    by_name = {p["name"]: p for p in proposals}
    assert set(by_name) >= {"LAB_NOTE", "report", "notes"}
    assert by_name["LAB_NOTE"]["members"] == [
        "LAB_NOTE_V2",
        "LAB_NOTE_V8",
        "LAB_NOTE_V17",
    ]
    assert by_name["LAB_NOTE"]["successor"] == "LAB_NOTE_V17"
    assert by_name["LAB_NOTE"]["supersedes"] == [
        {"newer": "LAB_NOTE_V8", "older": "LAB_NOTE_V2"},
        {"newer": "LAB_NOTE_V17", "older": "LAB_NOTE_V8"},
    ]
    assert by_name["notes"]["successor"] == "notes_20261211"

    # 只提议：卡片状态与资产 family_id 均未改变
    row = db.execute("SELECT status FROM cards WHERE id=?", (card_id,)).fetchone()
    assert row["status"] == "draft"
    assert db.execute("SELECT COUNT(*) FROM assets WHERE family_id IS NOT NULL").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM families").fetchone()[0] == 0
    assert len(list_proposals(db)) == len(proposals)

    # 幂等：重复运行不产生重复提议
    again = propose_families(db, pid)
    assert len(again) == len(proposals)
    assert db.execute("SELECT COUNT(*) FROM family_proposals").fetchone()[0] == len(proposals)


@pytest.mark.unit
def test_confirm_and_reject_are_explicit(conn) -> None:
    db, pid = conn
    for rel in ("family_V1.md", "family_V2.md", "other_V3.md", "other_V4.md"):
        _add_asset(db, pid, rel)
    proposals = {p["name"]: p for p in propose_families(db, pid)}
    fam_id = confirm_proposal(db, proposals["family"]["id"])
    fam = db.execute("SELECT * FROM families WHERE id=?", (fam_id,)).fetchone()
    assert fam["confirmed_by_user"] == 1
    linked = db.execute(
        "SELECT COUNT(*) FROM assets WHERE family_id=?", (fam_id,)
    ).fetchone()[0]
    assert linked == 2
    reject_proposal(db, proposals["other"]["id"])
    states = {p["name"]: p["state"] for p in list_proposals(db, state="proposed")}
    assert "other" not in states
    rejected = db.execute(
        "SELECT state FROM family_proposals WHERE id=?", (proposals["other"]["id"],)
    ).fetchone()[0]
    assert rejected == "rejected"
