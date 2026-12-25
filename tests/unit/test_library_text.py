"""TL2.1/TL2.2 段落分块、FTS5 检索、阅读清单视图与 PDF 适配器测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from provenio.adapters.pdf import extract_pdf
from provenio.registry.library import register_pdf
from provenio.registry.library_text import (
    PassageDraft,
    chunk_page_text,
    chunk_pages,
    reading_list_rows,
    record_metadata_sources,
    search_passages,
    set_reading_meta,
    store_passages,
)
from provenio.registry.migrations import init_db


def make_project(conn) -> int:
    return int(
        conn.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-12-15T00:00:00Z')"
        ).lastrowid
    )


def make_paper(conn, tmp_path: Path, pid: int):
    pdf = tmp_path / "synthetic_paper.txt"
    pdf.write_text("合成测试文件内容", encoding="utf-8")
    return register_pdf(
        conn,
        project_id=pid,
        pdf_path=str(pdf),
        first_page_text="Synthetic DOI 10.9999/provenio.fake.901",
        title_hint="Synthetic Paper",
        year_hint=2024,
    )


def build_pdf(pages: list[list[str]], info: dict[str, str] | None = None) -> bytes:
    objects: dict[int, bytes] = {}
    page_ids: list[int] = []
    next_id = 4
    for lines in pages:
        page_id, content_id = next_id, next_id + 1
        next_id += 2
        page_ids.append(page_id)
        stream_lines = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_lines.append(f"({escaped}) Tj T*")
        stream_lines.append("ET")
        stream = "\n".join(stream_lines).encode("latin-1")
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("latin-1")
        objects[content_id] = (
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
        )
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    info_id = None
    if info:
        info_id = next_id
        next_id += 1
        parts = " ".join(f"/{key} ({value})" for key, value in info.items())
        objects[info_id] = f"<< {parts} >>".encode("latin-1")
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for object_id in sorted(objects):
        offsets[object_id] = len(out)
        out += f"{object_id} 0 obj\n".encode() + objects[object_id] + b"\nendobj\n"
    xref_pos = len(out)
    max_id = max(objects)
    out += f"xref\n0 {max_id + 1}\n0000000000 65535 f \n".encode()
    for object_id in range(1, max_id + 1):
        out += f"{offsets.get(object_id, 0):010d} 00000 n \n".encode()
    trailer = f"<< /Size {max_id + 1} /Root 1 0 R"
    if info_id is not None:
        trailer += f" /Info {info_id} 0 R"
    trailer += " >>"
    out += f"trailer\n{trailer}\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    return bytes(out)


@pytest.mark.unit
def test_chunk_page_text_preserves_page_offsets_and_splits_long_blocks() -> None:
    text = (
        "Paragraph one about soil microbiome and drought.\n\n"
        "Paragraph two about oral microbiota transplantation and halitosis."
    )
    drafts = chunk_page_text(1, text)
    assert len(drafts) == 2
    assert all(isinstance(d, PassageDraft) and d.page == 1 for d in drafts)
    for draft in drafts:
        assert text[draft.char_start : draft.char_end] == draft.text
        assert draft.text_sha256 == hashlib.sha256(draft.text.encode("utf-8")).hexdigest()
    assert chunk_page_text(1, "   \n\n  ") == []

    long_text = " ".join(["microbiome"] * 80)
    long_drafts = chunk_page_text(2, long_text, max_chars=120, min_chars=20)
    assert len(long_drafts) > 1
    assert all(len(d.text) <= 120 for d in long_drafts)
    assert all(d.page == 2 for d in long_drafts)
    for draft in long_drafts:
        assert long_text[draft.char_start : draft.char_end] == draft.text

    merged = chunk_page_text(
        1,
        "A reasonably long paragraph about the oral microbiome in detail.\n\nTiny.",
        max_chars=200,
        min_chars=20,
    )
    assert len(merged) == 1
    assert "Tiny." in merged[0].text
    page_two = chunk_pages(["", "Page two text here."])
    assert len(page_two) == 1
    assert page_two[0].page == 2
    assert page_two[0].text == "Page two text here."


@pytest.mark.unit
def test_store_passages_and_fts_search_return_page_and_pointer(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    reg = make_paper(conn, tmp_path, pid)
    drafts = chunk_pages(
        [
            "Soil microbiome profiling reveals dysbiotic drought-associated "
            "microbiota. Sample size was 16 participants.",
            "Page two discusses oral microbiota transplantation for halitosis in rats.",
        ]
    )
    assert store_passages(conn, paper_id=reg.card_id, passages=drafts) == 2

    hits = search_passages(conn, "soil microbiome")
    assert len(hits) >= 1
    top = hits[0]
    assert top["page"] == 1
    assert top["paper_id"] == reg.card_id
    assert top["paper_title"] == "Synthetic Paper"
    assert top["doi"] == "10.9999/provenio.fake.901"
    assert top["snippet"]
    assert top["pointer"]["page"] == 1
    assert top["char_start"] <= top["char_end"]

    halitosis = search_passages(conn, "halitosis")
    assert halitosis[0]["page"] == 2

    mixed = search_passages(conn, "土壤菌群 drought")
    assert mixed and mixed[0]["page"] == 1

    short = search_passages(conn, "16")
    assert short and "16" in short[0]["snippet"]

    assert search_passages(conn, "halitosis", paper_id=9999) == []
    assert search_passages(conn, "   ") == []

    assert hits[0]["passage_id"] > 0
    store_passages(
        conn,
        paper_id=reg.card_id,
        passages=[drafts[1]],
    )
    assert search_passages(conn, "soil microbiome") == []
    assert search_passages(conn, "halitosis")
    row = conn.execute("SELECT COUNT(*) FROM passage WHERE paper_id=?", (reg.card_id,)).fetchone()
    assert row[0] == 1


@pytest.mark.unit
def test_metadata_sources_separate_and_reading_list_view(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "registry.db")
    pid = make_project(conn)
    reg = make_paper(conn, tmp_path, pid)
    recorded = record_metadata_sources(
        conn,
        paper_id=reg.card_id,
        pdf_metadata={"title": "PDF Title", "author": "PDF Author"},
        first_page_text="Synthetic DOI 10.9999/provenio.fake.901 and title line",
    )
    assert recorded["first_page"]["dois"] == ["10.9999/provenio.fake.901"]
    assert recorded["pdf_metadata"]["title"] == "PDF Title"
    extra = json.loads(
        conn.execute(
            "SELECT extra_json FROM paper WHERE card_id=?", (reg.card_id,)
        ).fetchone()[0]
    )
    assert extra["first_page"]["dois"] == ["10.9999/provenio.fake.901"]
    assert extra["pdf_metadata"] == {"title": "PDF Title", "author": "PDF Author"}

    rows = reading_list_rows(conn)
    assert len(rows) == 1
    assert rows[0]["priority"] == "未分级"
    assert rows[0]["topic"] == "未分类"
    assert rows[0]["author_year"] == "(2024)"
    assert rows[0]["title"] == "Synthetic Paper"
    assert rows[0]["notice_text"] == "未核验（尚未成功查询）"

    set_reading_meta(conn, paper_id=reg.card_id, priority="高", topic="土壤菌群")
    conn.execute(
        "UPDATE paper SET authors=?, venue=?, notice_status='none_found', "
        "notice_checked_at='2026-12-15T08:00:00+00:00' WHERE card_id=?",
        (json.dumps(["Alice", "Bob"], ensure_ascii=False), "虚构期刊", reg.card_id),
    )
    conn.commit()
    rows = reading_list_rows(conn, corpus="public")
    assert rows[0]["priority"] == "高"
    assert rows[0]["topic"] == "土壤菌群"
    assert rows[0]["author_year"] == "Alice 等 (2024)"
    assert rows[0]["venue"] == "虚构期刊"
    assert rows[0]["notice_text"] == "未检出通知（检索时间：2026-12-15T08:00:00+00:00）"
    assert reading_list_rows(conn, corpus="private") == []

    with pytest.raises(ValueError):
        record_metadata_sources(conn, paper_id=9999, pdf_metadata={}, first_page_text="")
    with pytest.raises(ValueError):
        store_passages(conn, paper_id=9999, passages=[])
    with pytest.raises(ValueError):
        set_reading_meta(conn, paper_id=9999, priority="高")
    with pytest.raises(ValueError):
        chunk_page_text(1, "text", max_chars=0, min_chars=0)


@pytest.mark.unit
def test_extract_pdf_uses_pypdf_for_pages_and_metadata(tmp_path: Path) -> None:
    pdf_path = tmp_path / "synthetic.pdf"
    pdf_path.write_bytes(
        build_pdf(
            [
                ["Synthetic first page paragraph.", "DOI 10.9999/provenio.fake.901"],
                ["Synthetic second page about oral microbiota."],
            ],
            info={"Title": "Synthetic PDF", "Author": "Test Author"},
        )
    )
    extraction = extract_pdf(pdf_path)
    assert extraction.page_count == 2
    assert len(extraction.pages) == 2
    assert "Synthetic first page paragraph." in extraction.pages[0]
    assert "oral microbiota" in extraction.pages[1]
    assert extraction.metadata["title"] == "Synthetic PDF"
    assert extraction.metadata["author"] == "Test Author"
    assert "creation_date" in extraction.metadata
    assert extract_pdf(pdf_path, max_pages=1).pages == [extraction.pages[0]]
