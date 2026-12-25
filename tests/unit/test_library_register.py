"""TL1.2 登记与去重测试（合成夹具）。"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from provenio.registry.library import (
    extract_dois,
    find_duplicate,
    normalize_doi,
    normalize_title,
    register_pdf,
)
from provenio.registry.migrations import init_db

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "library"


def make_project(conn) -> int:
    return int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-12-15T00:00:00Z')"
        ).lastrowid
    )


def copy_fixture(tmp_path: Path, name: str, target: str | None = None) -> Path:
    dest = tmp_path / (target or name)
    shutil.copyfile(FIXTURE_DIR / name, dest)
    return dest


@pytest.mark.unit
def test_extract_dois_handles_common_layout_noise() -> None:
    text = (
        "Article header\n"
        "DOI: 10.1126/science.aam6323.\n"
        "Link: https://dx.doi.org/10.5555/ABC.123)\n"
        "Wrapped: 10.1234/\nabc.def\n"
        "Hyphen: 10.1234/abc-\ndef\n"
        "Parens: (10.1016/S0140-6736(97)11096-0)\n"
        "Dup: 10.1126/science.aam6323\n"
        "Invalid: 10.1234/ and not-a-doi\n"
    )
    assert extract_dois(text) == [
        "10.1126/science.aam6323",
        "10.5555/abc.123",
        "10.1234/abc.def",
        "10.1234/abcdef",
        "10.1016/s0140-6736(97)11096-0",
    ]
    assert normalize_doi("doi: 10.1126/SCIENCE.aam6323") == "10.1126/science.aam6323"
    assert normalize_doi("not-a-doi") is None
    assert normalize_doi("10.1234/") is None


@pytest.mark.unit
def test_register_pdf_creates_card_and_stores_sha(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    pdf = copy_fixture(tmp_path, "paper_001.txt")
    text = (FIXTURE_DIR / "paper_001.txt").read_text(encoding="utf-8")

    reg = register_pdf(
        conn,
        project_id=pid,
        pdf_path=str(pdf),
        first_page_text=text,
        title_hint="虚构论文一：合成检索基线",
        year_hint=2021,
    )
    assert reg.created is True
    assert reg.duplicate_of is None
    assert reg.doi == "10.9999/provenio.fake.001"
    card = conn.execute("SELECT * FROM cards WHERE id=?", (reg.card_id,)).fetchone()
    assert card["kind"] == "paper"
    assert card["source_ref"] == f"paper:{reg.card_id}"
    assert card["source_path"] == str(pdf)
    paper = conn.execute("SELECT * FROM paper WHERE card_id=?", (reg.card_id,)).fetchone()
    expected_sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert paper["pdf_sha256"] == expected_sha
    assert paper["notice_status"] == "unchecked"
    assert paper["title"] == "虚构论文一：合成检索基线"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.unit
def test_duplicate_file_does_not_create_second_card(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    pdf = copy_fixture(tmp_path, "paper_001.txt")
    text = (FIXTURE_DIR / "paper_001.txt").read_text(encoding="utf-8")

    first = register_pdf(
        conn, project_id=pid, pdf_path=str(pdf), first_page_text=text,
        title_hint="虚构论文一：合成检索基线", year_hint=2021,
    )
    second = register_pdf(
        conn, project_id=pid, pdf_path=str(pdf), first_page_text=text,
        title_hint="虚构论文一：合成检索基线", year_hint=2021,
    )
    assert second.created is False
    assert second.duplicate_of == first.card_id
    assert conn.execute("SELECT COUNT(*) FROM paper").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM cards WHERE kind='paper'").fetchone()[0] == 1
    links = conn.execute(
        "SELECT src_id, dst_id, rel FROM links WHERE src_type='paper'"
    ).fetchall()
    assert [(r["src_id"], r["dst_id"], r["rel"]) for r in links] == [
        (str(first.card_id), str(pdf), "uses")
    ]


@pytest.mark.unit
def test_duplicate_by_doi_and_title_year(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    first_pdf = copy_fixture(tmp_path, "paper_001.txt", "first.txt")
    first_text = (FIXTURE_DIR / "paper_001.txt").read_text(encoding="utf-8")
    first = register_pdf(
        conn, project_id=pid, pdf_path=str(first_pdf), first_page_text=first_text,
        title_hint="虚构论文一：合成检索基线", year_hint=2021,
    )

    other_doi_pdf = tmp_path / "different-content.txt"
    other_doi_pdf.write_text("不同内容但同一 DOI", encoding="utf-8")
    by_doi = register_pdf(
        conn, project_id=pid, pdf_path=str(other_doi_pdf),
        first_page_text="DOI: 10.9999/PROVENIO.FAKE.001",
        title_hint="完全不同的标题", year_hint=1999,
    )
    assert by_doi.created is False
    assert by_doi.card_id == first.card_id

    title_pdf = copy_fixture(tmp_path, "paper_002.txt", "title-a.txt")
    second = register_pdf(
        conn, project_id=pid, pdf_path=str(title_pdf), first_page_text="",
        title_hint="虚构论文二：合成对照方法", year_hint=2022,
    )
    assert second.created is True
    title_pdf_2 = tmp_path / "title-b.txt"
    title_pdf_2.write_text("另一份文件，无 DOI，标题空格与句读不同", encoding="utf-8")
    by_title = register_pdf(
        conn, project_id=pid, pdf_path=str(title_pdf_2), first_page_text="",
        title_hint="  虚构论文二：合成对照方法。 ", year_hint=2022,
    )
    assert by_title.created is False
    assert by_title.card_id == second.card_id
    assert conn.execute("SELECT COUNT(*) FROM paper").fetchone()[0] == 2
    assert normalize_title("  A  B. ") == "a b"


@pytest.mark.unit
def test_same_doi_is_separate_across_corpora_and_errors(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    pub_pdf = copy_fixture(tmp_path, "paper_001.txt", "pub.txt")
    priv_pdf = copy_fixture(tmp_path, "paper_001.txt", "priv.txt")
    text = (FIXTURE_DIR / "paper_001.txt").read_text(encoding="utf-8")
    public = register_pdf(
        conn, project_id=pid, pdf_path=str(pub_pdf), corpus="public",
        first_page_text=text, title_hint="虚构论文一：合成检索基线", year_hint=2021,
    )
    private = register_pdf(
        conn, project_id=pid, pdf_path=str(priv_pdf), corpus="private",
        first_page_text=text, title_hint="虚构论文一：合成检索基线", year_hint=2021,
    )
    assert public.created and private.created
    assert public.card_id != private.card_id
    assert find_duplicate(
        conn, doi="10.9999/provenio.fake.001", title=None, year=None, corpus="public"
    ) == public.card_id
    with pytest.raises(ValueError):
        register_pdf(conn, project_id=pid, pdf_path=str(pub_pdf), corpus="shared")
    with pytest.raises(FileNotFoundError):
        register_pdf(conn, project_id=pid, pdf_path=str(tmp_path / "missing.pdf"))
