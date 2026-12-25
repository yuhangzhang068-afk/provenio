"""T1.6 检索测试：trigram、二元切分、排序与过滤。"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.registry.migrations import init_db
from provenio.registry.repository import make_bigrams, upsert_card
from provenio.registry.search import search


@pytest.fixture()
def conn(tmp_path: Path):
    db = init_db(tmp_path / "registry.db")
    pid = int(
        db.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-01-01T00:00:00+00:00')"
        ).lastrowid
    )
    db.commit()
    yield db, pid
    db.close()


def _card(db, pid, title, summary, status, updated_at, kind="result") -> int:
    card_id = upsert_card(
        db,
        pid,
        kind=kind,
        title=title,
        summary=summary,
        body=f"{title}\n{summary}",
        status=status,
        created_by="importer",
        source_ref=f"test:{title}:{status}",
    )
    db.execute("UPDATE cards SET updated_at=? WHERE id=?", (updated_at, card_id))
    db.commit()
    return card_id


@pytest.mark.unit
def test_trigram_query_matches_substring_and_orders_by_status(conn) -> None:
    db, pid = conn
    _card(db, pid, "未认领记录", "叶片代谢组有机酸比值", "unclaimed", "2026-12-14T00:00:00+00:00")
    _card(db, pid, "草稿记录", "叶片代谢组有机酸比值", "draft", "2026-12-14T00:00:00+00:00")
    _card(db, pid, "终稿记录", "叶片代谢组有机酸比值", "final", "2026-12-01T00:00:00+00:00")

    results = search(db, "代谢组")
    assert len(results) == 3
    assert all(r["matched_table"] == "docs_fts" for r in results)
    assert [r["status"] for r in results] == ["final", "draft", "unclaimed"]
    assert results[0]["snippet"].find("代谢组") >= 0


@pytest.mark.unit
def test_two_char_and_one_char_queries_use_bigram_table(conn) -> None:
    db, pid = conn
    _card(db, pid, "文档", "叶片代谢组有机酸比值", "final", "2026-12-14T00:00:00+00:00")
    two = search(db, "代谢")
    assert len(two) == 1
    assert two[0]["matched_table"] == "docs_bigram"
    one = search(db, "代")
    assert len(one) == 1
    assert one[0]["matched_table"] == "docs_bigram"
    four = search(db, "有机酸")
    assert len(four) == 1
    assert four[0]["matched_table"] == "docs_fts"
    assert search(db, "不存在词") == []


@pytest.mark.unit
def test_recency_breaks_ties_within_same_status(conn) -> None:
    db, pid = conn
    _card(db, pid, "旧终稿", "代谢组报告 旧", "final", "2025-01-01T00:00:00+00:00")
    _card(db, pid, "新终稿", "代谢组报告 新", "final", "2026-12-14T00:00:00+00:00")
    results = search(db, "代谢组")
    assert [r["title"] for r in results] == ["新终稿", "旧终稿"]


@pytest.mark.unit
def test_filters_and_limit(conn) -> None:
    db, pid = conn
    _card(db, pid, "表格记录", "代谢组 表格", "final", "2026-12-14T00:00:00+00:00", kind="table")
    _card(db, pid, "报告记录", "代谢组 报告", "final", "2026-12-14T00:00:00+00:00", kind="report")
    _card(db, pid, "草稿记录", "代谢组 草稿", "draft", "2026-12-14T00:00:00+00:00", kind="report")

    tables = search(db, "代谢组", kind="table")
    assert [r["title"] for r in tables] == ["表格记录"]
    drafts = search(db, "代谢组", status="draft")
    assert [r["title"] for r in drafts] == ["草稿记录"]
    limited = search(db, "代谢组", limit=1)
    assert len(limited) == 1
    other_project = search(db, "代谢组", project_id=pid + 99)
    assert other_project == []


@pytest.mark.unit
def test_snippet_falls_back_to_body_window_when_keyword_absent_from_summary(conn) -> None:
    db, pid = conn
    body = "前置说明。" * 40 + "关键数字 42 出现在正文中间。" + "后续说明。" * 40
    _card(db, pid, "含正文关键词的卡片", "摘要里没有目标词", "final", "2026-12-14T00:00:00+00:00")
    db.execute("UPDATE cards SET body=? WHERE title=?", (body, "含正文关键词的卡片"))
    db.execute(
        "UPDATE docs_fts SET body_trigram=? WHERE rowid=(SELECT id FROM cards WHERE title=?)",
        (body, "含正文关键词的卡片"),
    )
    db.execute(
        "UPDATE docs_bigram SET body_bigram=? WHERE rowid=(SELECT id FROM cards WHERE title=?)",
        (make_bigrams(body), "含正文关键词的卡片"),
    )
    db.commit()

    results = search(db, "关键数字")
    assert len(results) == 1
    snippet = results[0]["snippet"]
    assert "关键数字" in snippet
    assert "摘要里没有目标词" not in snippet
    assert len(snippet) < len(body)

    two_char = search(db, "正文")
    assert len(two_char) == 1
    assert two_char[0]["matched_table"] == "docs_bigram"
    assert "正文" in two_char[0]["snippet"]


@pytest.mark.unit
def test_snippet_prefers_summary_window_and_is_case_insensitive(conn) -> None:
    db, pid = conn
    _card(db, pid, "摘要命中", "叶片代谢组有机酸比值", "final", "2026-12-14T00:00:00+00:00")
    _card(db, pid, "正文命中", "摘要无关内容", "final", "2026-12-14T00:00:00+00:00")
    db.execute("UPDATE cards SET body=? WHERE title=?", ("Refit 模型在正文中出现", "正文命中"))
    db.commit()
    db.execute(
        "UPDATE docs_fts SET body_trigram=? WHERE rowid=(SELECT id FROM cards WHERE title=?)",
        ("Refit 模型在正文中出现", "正文命中"),
    )
    db.commit()

    from_summary = search(db, "有机酸")[0]
    assert "有机酸" in from_summary["snippet"]
    assert "叶片代谢组" in from_summary["snippet"]

    from_body = search(db, "Refit")[0]
    assert "Refit" in from_body["snippet"]
    assert "摘要无关内容" not in from_body["snippet"]


@pytest.mark.unit
def test_snippet_falls_back_to_prefix_when_keyword_absent_everywhere(conn) -> None:
    db, pid = conn
    _card(db, pid, "无关键词卡片", "只有摘要文本", "final", "2026-12-14T00:00:00+00:00")
    results = search(db, "不存在的词xyz")
    assert results == []
