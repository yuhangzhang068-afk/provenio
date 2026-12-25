"""TL1.4 通知状态与导出文案测试（离线合成夹具）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from provenio.adapters.literature import normalize_verify_payload, reset_rate_limits
from provenio.registry.library import (
    apply_literature_result,
    derive_notice_status,
    export_notice_rows,
    get_paper_notice,
    notice_export_text,
    register_pdf,
)
from provenio.registry.migrations import init_db

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "literature"
PAPER_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "library"
CHECKED_AT = "2026-12-15T10:30:00+00:00"


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def make_project(conn) -> int:
    return int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-12-15T00:00:00Z')"
        ).lastrowid
    )


def register_fixture(conn, pid: int, tmp_path: Path, name: str = "paper_003.txt"):
    pdf = tmp_path / name
    pdf.write_bytes((PAPER_DIR / name).read_bytes())
    text = (PAPER_DIR / name).read_text(encoding="utf-8")
    papers = json.loads((PAPER_DIR / "papers.json").read_text(encoding="utf-8"))["papers"]
    meta = next(p for p in papers if p["text_file"] == name)
    return register_pdf(
        conn,
        project_id=pid,
        pdf_path=str(pdf),
        first_page_text=text,
        title_hint=meta["title"],
        year_hint=meta["year"],
    )


@pytest.mark.unit
def test_retracted_notice_is_classified_from_pubmed_and_crossref() -> None:
    normalized = normalize_verify_payload(
        load_fixture("verify_retracted.json"), checked_at=CHECKED_AT
    )
    sources = normalized["sources"]
    assert sources["pubmed"]["notice"] == "retracted"
    assert sources["crossref"]["notice"] == "retracted"
    assert sources["europe_pmc"]["notice"] == ""
    assert sources["pubmed_doi_lookup"]["notice"] == ""
    assert derive_notice_status(sources) == ("retracted", CHECKED_AT)


@pytest.mark.unit
def test_notice_classification_for_concern_corrected_and_precedence() -> None:
    payload = load_fixture("verify_retracted.json")
    pubmed = payload["sources"]["pubmed"]
    crossref = payload["sources"]["crossref"]["10.9999/provenio.fake.003"]

    pubmed["records"][0]["publication_types"] = ["Journal Article", "Expression of Concern"]
    pubmed["records"][0]["linked_notices"] = []
    crossref["record"]["updated_by"] = []
    concern = normalize_verify_payload(payload, checked_at=CHECKED_AT)
    assert concern["sources"]["pubmed"]["notice"] == "concern"
    assert derive_notice_status(concern["sources"])[0] == "concern"

    pubmed["records"][0]["publication_types"] = ["Journal Article"]
    pubmed["records"][0]["linked_notices"] = [{"type": "ErratumIn", "pmid": "90000098"}]
    corrected = normalize_verify_payload(payload, checked_at=CHECKED_AT)
    assert corrected["sources"]["pubmed"]["notice"] == "corrected"
    assert derive_notice_status(corrected["sources"])[0] == "corrected"

    crossref["record"]["updated_by"] = [{"type": "correction"}]
    both = normalize_verify_payload(payload, checked_at=CHECKED_AT)
    assert both["sources"]["pubmed"]["notice"] == "corrected"
    assert both["sources"]["crossref"]["notice"] == "corrected"
    assert derive_notice_status(both["sources"])[0] == "corrected"

    pubmed["records"][0]["linked_notices"] = [{"type": "ExpressionOfConcernIn"}]
    crossref["record"]["updated_by"] = [{"type": "retraction"}]
    mixed = normalize_verify_payload(payload, checked_at=CHECKED_AT)
    assert mixed["sources"]["pubmed"]["notice"] == "concern"
    assert mixed["sources"]["crossref"]["notice"] == "retracted"
    assert derive_notice_status(mixed["sources"])[0] == "retracted"


@pytest.mark.unit
def test_apply_retracted_updates_card_state_and_export_consistency(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    reg = register_fixture(conn, pid, tmp_path)
    normalized = normalize_verify_payload(
        load_fixture("verify_retracted.json"), checked_at=CHECKED_AT
    )
    status = apply_literature_result(
        conn, paper_id=reg.card_id, result=normalized, fetched_at=CHECKED_AT
    )
    assert status == "retracted"
    paper = conn.execute("SELECT * FROM paper WHERE card_id=?", (reg.card_id,)).fetchone()
    assert paper["notice_status"] == "retracted"
    assert paper["notice_checked_at"] == CHECKED_AT
    stored = json.loads(paper["source_status_json"])
    assert stored["sources"]["pubmed"]["notice"] == "retracted"
    view = conn.execute(
        "SELECT notice_status, notice_checked_at FROM v_library_papers WHERE card_id=?",
        (reg.card_id,),
    ).fetchone()
    assert (view["notice_status"], view["notice_checked_at"]) == ("retracted", CHECKED_AT)

    notice = get_paper_notice(conn, paper_id=reg.card_id)
    assert notice == {
        "status": "retracted",
        "checked_at": CHECKED_AT,
        "text": "已检出撤稿通知",
    }
    rows = export_notice_rows(conn, corpus="public")
    assert len(rows) == 1
    assert rows[0]["card_id"] == reg.card_id
    assert rows[0]["notice_status"] == "retracted"
    assert rows[0]["notice_text"] == "已检出撤稿通知"
    assert export_notice_rows(conn, corpus="private") == []
    assert get_paper_notice(conn, paper_id=9999) is None


@pytest.mark.unit
def test_none_found_export_never_claims_verified_safe(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    reg = register_fixture(conn, pid, tmp_path, "paper_001.txt")
    normalized = normalize_verify_payload(
        load_fixture("verify_success.json"), checked_at=CHECKED_AT
    )
    assert apply_literature_result(conn, paper_id=reg.card_id, result=normalized) == "none_found"
    notice = get_paper_notice(conn, paper_id=reg.card_id)
    assert notice is not None
    assert notice["status"] == "none_found"
    assert notice["text"] == f"未检出通知（检索时间：{CHECKED_AT}）"
    for forbidden in ("已核验无问题", "无问题", "安全"):
        assert forbidden not in notice["text"]

    rows = export_notice_rows(conn)
    serialized = json.dumps(rows, ensure_ascii=False)
    assert "已核验无问题" not in serialized
    assert rows[0]["notice_text"] == f"未检出通知（检索时间：{CHECKED_AT}）"
    assert rows[0]["notice_status"] == "none_found"

    paper = conn.execute("SELECT * FROM paper WHERE card_id=?", (reg.card_id,)).fetchone()
    assert paper["notice_checked_at"] == CHECKED_AT
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.unit
def test_unchecked_and_all_export_texts() -> None:
    text = notice_export_text("none_found", "2026-12-15T10:30:00+00:00")
    assert text == "未检出通知（检索时间：2026-12-15T10:30:00+00:00）"
    assert notice_export_text("none_found", None) == "未检出通知（检索时间：未知）"
    assert notice_export_text("retracted", None) == "已检出撤稿通知"
    assert notice_export_text("corrected", None) == "已检出更正通知"
    assert notice_export_text("concern", None) == "已检出关注声明"
    assert notice_export_text("unchecked", None) == "未核验（尚未成功查询）"
    for status in ("retracted", "corrected", "concern", "unchecked"):
        assert "已核验无问题" not in notice_export_text(status, "2026-12-15T10:30:00+00:00")
