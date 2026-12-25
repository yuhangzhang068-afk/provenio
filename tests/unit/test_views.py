"""T1.9 Datasette 预置视图测试（合成数据）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from provenio.registry.migrations import init_db


@pytest.mark.unit
def test_preset_views_return_expected_rows(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = conn.execute(
        "INSERT INTO projects(name, created_at) VALUES ('demo', 't')"
    ).lastrowid
    conn.execute(
        "INSERT INTO cards(project_id, kind, title, status, created_by, "
        "confirmed_by_user, created_at, updated_at) "
        "VALUES (?, 'result', 'A 已确认终稿', 'final', 'human', 1, 't', '2026-12-01')",
        (pid,),
    )
    conn.execute(
        "INSERT INTO cards(project_id, kind, title, status, created_by, "
        "confirmed_by_user, created_at, updated_at) "
        "VALUES (?, 'result', 'B 未认领卡', 'unclaimed', 'agent', 0, 't', '2026-12-14')",
        (pid,),
    )
    conn.execute(
        "INSERT INTO family_proposals(name, rule, members_json, successor, created_at, state) "
        "VALUES ('LAB_NOTE', '升序', ?, 'LAB_NOTE_V17', 't', 'proposed')",
        (json.dumps(["LAB_NOTE_V2", "LAB_NOTE_V17"]),),
    )
    conn.commit()

    recent = conn.execute("SELECT title FROM v_recent_changes").fetchall()
    assert [r["title"] for r in recent] == ["B 未认领卡", "A 已确认终稿"]
    unclaimed = conn.execute("SELECT title FROM v_unclaimed_cards").fetchall()
    assert [r["title"] for r in unclaimed] == ["B 未认领卡"]
    fam = conn.execute(
        "SELECT family, successor, member, member_order FROM v_version_families "
        "ORDER BY member_order"
    ).fetchall()
    assert [(r["member"], r["member_order"]) for r in fam] == [
        ("LAB_NOTE_V2", 1),
        ("LAB_NOTE_V17", 2),
    ]
    assert all(r["family"] == "LAB_NOTE" and r["successor"] == "LAB_NOTE_V17" for r in fam)
