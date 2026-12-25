"""TL1.3 元数据适配器与结果落库测试（全部离线，使用录制假输出）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from provenio.adapters.literature import (
    AdapterResult,
    classify_source_status,
    normalize_verify_payload,
    reset_rate_limits,
    search_literature,
    verify_identifier,
)
from provenio.registry.library import (
    apply_literature_result,
    derive_notice_status,
    notice_export_text,
    register_pdf,
)
from provenio.registry.migrations import init_db

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "literature"
PAPER_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "library"
CHECKED_AT = "2026-12-15T08:00:00+00:00"


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def make_runner(payload_or_stdout, *, returncode: int = 0, stderr: str = "", calls=None):
    stdout = (
        payload_or_stdout
        if isinstance(payload_or_stdout, str)
        else json.dumps(payload_or_stdout, ensure_ascii=False)
    )

    def runner(command, **kwargs):
        if calls is not None:
            calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, returncode, stdout=stdout, stderr=stderr)

    return runner


def make_project(conn) -> int:
    return int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-12-15T00:00:00Z')"
        ).lastrowid
    )


def register_fixture_paper(conn, pid: int, tmp_path: Path):
    pdf = tmp_path / "paper.txt"
    pdf.write_bytes((PAPER_DIR / "paper_001.txt").read_bytes())
    text = (PAPER_DIR / "paper_001.txt").read_text(encoding="utf-8")
    return register_pdf(
        conn,
        project_id=pid,
        pdf_path=str(pdf),
        first_page_text=text,
        title_hint="占位标题",
        year_hint=1999,
    )


@pytest.mark.unit
def test_verify_identifier_builds_command_and_parses_json(tmp_path: Path) -> None:
    payload = load_fixture("verify_success.json")
    calls: list = []
    result = verify_identifier(
        "10.9999/provenio.fake.001",
        script=tmp_path / "fake.py",
        runner=make_runner(payload, calls=calls),
        sleep=lambda _: None,
        clock=lambda: 10.0,
    )
    assert result.ok is True
    assert result.payload["identifier"] == "10.9999/provenio.fake.001"
    command, kwargs = calls[0]
    assert command == [
        sys.executable,
        str(tmp_path / "fake.py"),
        "verify",
        "10.9999/provenio.fake.001",
    ]
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["timeout"] == 20.0
    assert isinstance(result.payload["sources"], dict)


@pytest.mark.unit
def test_search_literature_builds_command_and_throttles(tmp_path: Path) -> None:
    calls: list = []
    runner = make_runner(load_fixture("search_ok.json"), calls=calls)
    now = [5.0]
    slept: list[float] = []

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    first = search_literature(
        "oral microbiome",
        provider="pubmed",
        limit=3,
        script=tmp_path / "fake.py",
        runner=runner,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    second = search_literature(
        "oral microbiome",
        provider="pubmed",
        limit=3,
        script=tmp_path / "fake.py",
        runner=runner,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert first.ok and second.ok
    assert slept == [pytest.approx(0.34)]
    assert calls[0][0] == [
        sys.executable,
        str(tmp_path / "fake.py"),
        "search",
        "oral microbiome",
        "--provider",
        "pubmed",
        "--limit",
        "3",
    ]


@pytest.mark.unit
def test_verify_identifier_handles_timeout_nonzero_and_bad_json(tmp_path: Path) -> None:
    def timeout_runner(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout", 0))

    def os_error_runner(command, **kwargs):
        raise OSError("no such interpreter")

    timed_out = verify_identifier(
        "10.9999/provenio.fake.001",
        script=tmp_path / "fake.py",
        runner=timeout_runner,
        sleep=lambda _: None,
        clock=lambda: 1.0,
    )
    assert timed_out.ok is False
    assert timed_out.error_code == "timeout"
    assert timed_out.payload == {}

    failed = verify_identifier(
        "10.9999/provenio.fake.001",
        script=tmp_path / "fake.py",
        runner=make_runner("", returncode=2, stderr="boom"),
        sleep=lambda _: None,
        clock=lambda: 2.0,
    )
    assert failed.ok is False
    assert failed.error_code == "nonzero_exit"
    assert failed.detail == "boom"

    bad_json = verify_identifier(
        "10.9999/provenio.fake.001",
        script=tmp_path / "fake.py",
        runner=make_runner("not json"),
        sleep=lambda _: None,
        clock=lambda: 3.0,
    )
    assert bad_json.ok is False
    assert bad_json.error_code == "invalid_json"

    not_object = verify_identifier(
        "10.9999/provenio.fake.001",
        script=tmp_path / "fake.py",
        runner=make_runner("[1, 2]"),
        sleep=lambda _: None,
        clock=lambda: 4.0,
    )
    assert not_object.ok is False
    assert not_object.error_code == "invalid_json"

    exec_failed = verify_identifier(
        "10.9999/provenio.fake.001",
        script=tmp_path / "fake.py",
        runner=os_error_runner,
        sleep=lambda _: None,
        clock=lambda: 5.0,
    )
    assert exec_failed.ok is False
    assert exec_failed.error_code == "exec_error"


@pytest.mark.unit
def test_verify_identifier_runs_real_subprocess_with_fake_script(tmp_path: Path) -> None:
    script = tmp_path / "fake_lit.py"
    payload = load_fixture("verify_success.json")
    script.write_text(
        "import json, sys\n"
        f"PAYLOAD = {json.dumps(payload, ensure_ascii=False)!r}\n"
        "if sys.argv[1] == 'verify':\n"
        "    print(PAYLOAD)\n"
        "else:\n"
        "    sys.exit(3)\n",
        encoding="utf-8",
    )
    ok = verify_identifier(
        "10.9999/provenio.fake.001",
        script=script,
        timeout_s=10.0,
        sleep=lambda _: None,
    )
    assert ok.ok is True
    assert ok.payload["kind"] == "doi"

    reset_rate_limits()
    failed = search_literature(
        "topic",
        provider="pubmed",
        script=script,
        timeout_s=10.0,
        sleep=lambda _: None,
    )
    assert failed.ok is False
    assert failed.error_code == "nonzero_exit"


@pytest.mark.unit
def test_normalize_verify_payload_success() -> None:
    normalized = normalize_verify_payload(
        load_fixture("verify_success.json"), checked_at=CHECKED_AT
    )
    assert normalized["checked_at"] == CHECKED_AT
    assert normalized["identity_conflict"] is False
    assert normalized["notice_scope"] == "合成夹具：仅用于测试，不对应真实记录。"
    sources = normalized["sources"]
    assert list(sources) == ["europe_pmc", "pubmed_doi_lookup", "pubmed", "crossref"]
    assert all(entry["status"] == "ok" for entry in sources.values())
    assert all(entry["checked_at"] == CHECKED_AT for entry in sources.values())
    metadata = normalized["metadata"]
    assert metadata == {
        "doi": "10.9999/provenio.fake.001",
        "pmid": "90000001",
        "title": "虚构论文一：合成检索基线",
        "authors": ["测试作者甲", "测试作者乙"],
        "year": 2021,
        "venue": "虚构期刊 A",
    }


@pytest.mark.unit
def test_normalize_verify_payload_one_source_failed() -> None:
    normalized = normalize_verify_payload(
        load_fixture("verify_one_source_failed.json"), checked_at=CHECKED_AT
    )
    sources = normalized["sources"]
    assert sources["europe_pmc"]["status"] == "timeout"
    assert sources["europe_pmc"]["raw_status"] == "network_unavailable_or_timeout"
    for name in ("pubmed_doi_lookup", "pubmed", "crossref"):
        assert sources[name]["status"] == "ok"
    assert normalized["metadata"]["title"] == "虚构论文二：合成对照方法"
    assert normalized["metadata"]["authors"] == ["测试作者丙"]
    assert normalized["metadata"]["year"] == 2022
    status, checked_at = derive_notice_status(sources)
    assert (status, checked_at) == ("none_found", CHECKED_AT)


@pytest.mark.unit
def test_normalize_verify_payload_all_failed() -> None:
    normalized = normalize_verify_payload(
        load_fixture("verify_all_failed.json"), checked_at=CHECKED_AT
    )
    sources = normalized["sources"]
    assert sources["europe_pmc"]["status"] == "timeout"
    assert sources["pubmed_doi_lookup"]["status"] == "timeout"
    assert sources["pubmed"]["status"] == "unavailable"
    assert sources["crossref"]["status"] == "unavailable"
    assert all(entry["status"] != "ok" for entry in sources.values())
    assert normalized["metadata"]["title"] == ""
    assert normalized["metadata"]["doi"] == "10.9999/provenio.fake.003"
    assert derive_notice_status(sources) == ("unchecked", None)
    assert notice_export_text("unchecked", None) == "未核验（尚未成功查询）"


@pytest.mark.unit
def test_classify_source_status_and_missing_sources() -> None:
    assert classify_source_status("OK") == "ok"
    assert classify_source_status("timeout") == "timeout"
    assert classify_source_status("network_unavailable_or_timeout") == "timeout"
    assert classify_source_status("network_error") == "unavailable"
    assert classify_source_status("server_error") == "error"
    normalized = normalize_verify_payload({}, checked_at=CHECKED_AT)
    assert [entry["status"] for entry in normalized["sources"].values()] == [
        "error",
        "error",
        "error",
        "error",
    ]
    assert all(entry["raw_status"] == "missing" for entry in normalized["sources"].values())


@pytest.mark.unit
def test_apply_literature_result_updates_paper_card_and_sources(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    reg = register_fixture_paper(conn, pid, tmp_path)
    normalized = normalize_verify_payload(
        load_fixture("verify_success.json"), checked_at=CHECKED_AT
    )
    status = apply_literature_result(
        conn, paper_id=reg.card_id, result=normalized, fetched_at=CHECKED_AT
    )
    assert status == "none_found"
    paper = conn.execute("SELECT * FROM paper WHERE card_id=?", (reg.card_id,)).fetchone()
    assert paper["doi"] == "10.9999/provenio.fake.001"
    assert paper["pmid"] == "90000001"
    assert paper["title"] == "虚构论文一：合成检索基线"
    assert json.loads(paper["authors"]) == ["测试作者甲", "测试作者乙"]
    assert paper["year"] == 2021
    assert paper["venue"] == "虚构期刊 A"
    assert paper["meta_source"] == "europe_pmc+pubmed_doi_lookup+pubmed+crossref"
    assert paper["meta_fetched_at"] == CHECKED_AT
    assert paper["notice_status"] == "none_found"
    assert paper["notice_checked_at"] == CHECKED_AT
    stored = json.loads(paper["source_status_json"])
    assert stored["checked_at"] == CHECKED_AT
    assert stored["identity_conflict"] is False
    assert stored["sources"]["pubmed"]["status"] == "ok"
    card = conn.execute("SELECT * FROM cards WHERE id=?", (reg.card_id,)).fetchone()
    assert card["title"] == "虚构论文一：合成检索基线"
    assert json.loads(card["extra_json"])["title_source"] == "metadata"
    hits = conn.execute(
        "SELECT rowid FROM docs_fts WHERE docs_fts MATCH ?", ('"合成检索基线"',)
    ).fetchall()
    assert [int(row["rowid"]) for row in hits] == [reg.card_id]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.unit
def test_apply_literature_result_partial_and_all_failed(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    first = register_fixture_paper(conn, pid, tmp_path)
    partial = normalize_verify_payload(
        load_fixture("verify_one_source_failed.json"), checked_at=CHECKED_AT
    )
    assert apply_literature_result(conn, paper_id=first.card_id, result=partial) == "none_found"
    paper = conn.execute("SELECT * FROM paper WHERE card_id=?", (first.card_id,)).fetchone()
    assert paper["meta_source"] == "pubmed_doi_lookup+pubmed+crossref"
    stored = json.loads(paper["source_status_json"])
    assert stored["sources"]["europe_pmc"]["status"] == "timeout"
    assert paper["notice_checked_at"] == CHECKED_AT

    pdf = tmp_path / "paper-2.txt"
    pdf.write_text("另一篇合成文献内容", encoding="utf-8")
    second = register_pdf(
        conn,
        project_id=pid,
        pdf_path=str(pdf),
        first_page_text="",
        title_hint="占位标题二",
        year_hint=1998,
    )
    failed = normalize_verify_payload(
        load_fixture("verify_all_failed.json"),
        checked_at="2026-12-15T09:00:00+00:00",
    )
    status = apply_literature_result(
        conn, paper_id=second.card_id, result=failed, fetched_at="2026-12-15T09:00:00+00:00"
    )
    assert status == "unchecked"
    paper2 = conn.execute("SELECT * FROM paper WHERE card_id=?", (second.card_id,)).fetchone()
    assert paper2["meta_source"] == ""
    assert paper2["notice_status"] == "unchecked"
    assert paper2["notice_checked_at"] is None
    assert paper2["meta_fetched_at"] == "2026-12-15T09:00:00+00:00"
    assert json.loads(paper2["source_status_json"])["checked_at"] == "2026-12-15T09:00:00+00:00"
    card2 = conn.execute("SELECT * FROM cards WHERE id=?", (second.card_id,)).fetchone()
    assert card2["title"] == "占位标题二"

    with pytest.raises(ValueError):
        apply_literature_result(conn, paper_id=9999, result=partial)


@pytest.mark.unit
def test_apply_literature_result_flags_doi_conflict_without_overwriting(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    reg_pdf = tmp_path / "no-doi.txt"
    reg_pdf.write_text("首页无 DOI 的合成文献", encoding="utf-8")
    reg = register_pdf(
        conn,
        project_id=pid,
        pdf_path=str(reg_pdf),
        first_page_text="",
        title_hint="待补题录文献",
        year_hint=2020,
    )
    other = register_fixture_paper(conn, pid, tmp_path)
    assert other.created
    normalized = normalize_verify_payload(
        load_fixture("verify_success.json"), checked_at=CHECKED_AT
    )
    # 先让 reg 持有另一篇未冲突 DOI，模拟题录发现与本地记录不同的 DOI
    conn.execute(
        "UPDATE paper SET doi='10.9999/provenio.fake.999' WHERE card_id=?", (reg.card_id,)
    )
    conn.commit()
    apply_literature_result(conn, paper_id=reg.card_id, result=normalized)
    stored = json.loads(
        conn.execute(
            "SELECT source_status_json FROM paper WHERE card_id=?", (reg.card_id,)
        ).fetchone()["source_status_json"]
    )
    assert stored["identity_conflict"] is True


@pytest.mark.unit
def test_derive_notice_status_precedence_and_export_text() -> None:
    base = {"checked_at": CHECKED_AT}
    assert derive_notice_status(
        {
            "a": {**base, "status": "ok", "notice": "corrected"},
            "b": {**base, "status": "ok", "notice": "concern"},
            "c": {**base, "status": "ok", "notice": "retracted"},
        }
    ) == ("retracted", CHECKED_AT)
    assert derive_notice_status(
        {
            "a": {**base, "status": "ok", "notice": "concern"},
            "b": {**base, "status": "ok", "notice": "corrected"},
        }
    ) == ("concern", CHECKED_AT)
    assert derive_notice_status(
        {
            "a": {**base, "status": "ok", "notice": "corrected"},
            "b": {**base, "status": "ok"},
        }
    ) == ("corrected", CHECKED_AT)
    assert derive_notice_status({"a": {**base, "status": "ok"}}) == ("none_found", CHECKED_AT)
    assert notice_export_text("none_found", CHECKED_AT) == (
        "未检出通知（检索时间：2026-12-15T08:00:00+00:00）"
    )
    assert notice_export_text("retracted", CHECKED_AT) == "已检出撤稿通知"
    assert notice_export_text("corrected", CHECKED_AT) == "已检出更正通知"
    assert notice_export_text("concern", CHECKED_AT) == "已检出关注声明"
    assert notice_export_text("unchecked", None) == "未核验（尚未成功查询）"
    assert "已核验无问题" not in notice_export_text("none_found", CHECKED_AT)
    assert AdapterResult(True, {}).ok is True
