"""文献库 L2：PDF 文本分块入库、段落 FTS5 检索与阅读清单辅助（TL2.1/TL2.2）。"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass

from provenio.registry.library import extract_dois

DEFAULT_MAX_CHARS = 900
DEFAULT_MIN_CHARS = 60
BLANK_LINE_RE = re.compile(r"\n[ \t]*\n+")
SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?。！？])\s+")


@dataclass(frozen=True)
class PassageDraft:
    page: int
    char_start: int
    char_end: int
    text: str
    text_sha256: str


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _split_long(text: str, start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    pieces: list[tuple[int, int]] = []
    cursor = start
    while cursor < end:
        if end - cursor <= max_chars:
            piece_start, piece_end = _trim(text, cursor, end)
            if piece_start < piece_end:
                pieces.append((piece_start, piece_end))
            break
        window = text[cursor : cursor + max_chars]
        cut = cursor + len(window)
        sentence_cuts = [m.end() for m in SENTENCE_BREAK_RE.finditer(window)]
        if sentence_cuts and sentence_cuts[-1] >= len(window) * 0.4:
            cut = cursor + sentence_cuts[-1]
        else:
            space = window.rfind(" ")
            if space >= len(window) * 0.4:
                cut = cursor + space
        piece_start, piece_end = _trim(text, cursor, cut)
        if piece_start < piece_end:
            pieces.append((piece_start, piece_end))
        cursor = max(cut, cursor + 1)
        while cursor < end and text[cursor].isspace():
            cursor += 1
    return pieces


def _paragraph_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    cursor = 0
    for match in BLANK_LINE_RE.finditer(text):
        span = _trim(text, cursor, match.start())
        if span[0] < span[1]:
            spans.append(span)
        cursor = match.end()
    span = _trim(text, cursor, len(text))
    if span[0] < span[1]:
        spans.append(span)
    return spans


def chunk_page_text(
    page: int,
    text: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    min_chars: int = DEFAULT_MIN_CHARS,
) -> list[PassageDraft]:
    """把单页文本按段落分块，保留页码与页内字符范围；过短块并入同页前块。"""
    if max_chars < 1 or min_chars < 0:
        raise ValueError("max_chars 必须 >= 1 且 min_chars 必须 >= 0")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        return []
    pieces: list[tuple[int, int]] = []
    for start, end in _paragraph_spans(normalized):
        if end - start > max_chars:
            pieces.extend(_split_long(normalized, start, end, max_chars))
        else:
            pieces.append((start, end))
    merged: list[tuple[int, int]] = []
    for start, end in pieces:
        if merged:
            prev_start, prev_end = merged[-1]
            if end - start < min_chars and end - prev_start <= max_chars:
                merged[-1] = (prev_start, end)
                continue
        merged.append((start, end))
    drafts: list[PassageDraft] = []
    for start, end in merged:
        piece = normalized[start:end]
        if not piece.strip():
            continue
        drafts.append(
            PassageDraft(
                page=page,
                char_start=start,
                char_end=end,
                text=piece,
                text_sha256=hashlib.sha256(piece.encode("utf-8")).hexdigest(),
            )
        )
    return drafts


def chunk_pages(
    pages: list[str],
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    min_chars: int = DEFAULT_MIN_CHARS,
) -> list[PassageDraft]:
    drafts: list[PassageDraft] = []
    for index, text in enumerate(pages, start=1):
        drafts.extend(chunk_page_text(index, text, max_chars=max_chars, min_chars=min_chars))
    return drafts


def store_passages(
    conn: sqlite3.Connection,
    *,
    paper_id: int,
    passages: list[PassageDraft],
    replace: bool = True,
) -> int:
    """写入 passage（同步触发器维护 passage_fts）；replace=True 时先清空该论文旧段落。"""
    exists = conn.execute("SELECT 1 FROM paper WHERE card_id=?", (paper_id,)).fetchone()
    if exists is None:
        raise ValueError(f"paper 不存在: {paper_id}")
    if replace:
        conn.execute("DELETE FROM passage WHERE paper_id=?", (paper_id,))
    for draft in passages:
        conn.execute(
            "INSERT INTO passage(paper_id, section, page, char_start, char_end, text, "
            "text_sha256) VALUES (?, '', ?, ?, ?, ?, ?)",
            (
                paper_id,
                draft.page,
                draft.char_start,
                draft.char_end,
                draft.text,
                draft.text_sha256,
            ),
        )
    conn.commit()
    return len(passages)


def _load_extra(raw: str | None) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def record_metadata_sources(
    conn: sqlite3.Connection,
    *,
    paper_id: int,
    pdf_metadata: dict,
    first_page_text: str,
) -> dict:
    """把首页元数据与 PDF 文档元数据分开写入 paper.extra_json。"""
    row = conn.execute("SELECT extra_json FROM paper WHERE card_id=?", (paper_id,)).fetchone()
    if row is None:
        raise ValueError(f"paper 不存在: {paper_id}")
    extra = _load_extra(row["extra_json"])
    first_page = {
        "page": 1,
        "char_count": len(first_page_text),
        "text_sha256": hashlib.sha256(first_page_text.encode("utf-8")).hexdigest(),
        "dois": extract_dois(first_page_text),
    }
    extra["first_page"] = first_page
    extra["pdf_metadata"] = dict(pdf_metadata)
    conn.execute(
        "UPDATE paper SET extra_json=? WHERE card_id=?",
        (json.dumps(extra, ensure_ascii=False, sort_keys=True), paper_id),
    )
    conn.commit()
    return {"first_page": first_page, "pdf_metadata": dict(pdf_metadata)}


def set_reading_meta(
    conn: sqlite3.Connection,
    *,
    paper_id: int,
    priority: str | None = None,
    topic: str | None = None,
) -> dict:
    """设置阅读清单的优先级/主题（存 paper.extra_json.reading）。"""
    row = conn.execute("SELECT extra_json FROM paper WHERE card_id=?", (paper_id,)).fetchone()
    if row is None:
        raise ValueError(f"paper 不存在: {paper_id}")
    extra = _load_extra(row["extra_json"])
    reading = extra.get("reading")
    if not isinstance(reading, dict):
        reading = {}
    if priority is not None:
        reading["priority"] = str(priority).strip()
    if topic is not None:
        reading["topic"] = str(topic).strip()
    extra["reading"] = reading
    conn.execute(
        "UPDATE paper SET extra_json=? WHERE card_id=?",
        (json.dumps(extra, ensure_ascii=False, sort_keys=True), paper_id),
    )
    conn.commit()
    return dict(reading)


def _fts_expr(terms: list[str], operator: str) -> str | None:
    usable = [term for term in terms if len(term) >= 3]
    if not usable:
        return None
    return f" {operator} ".join('"' + term.replace('"', '""') + '"' for term in usable)


def _query_terms(query: str) -> list[str]:
    return [term for term in re.split(r"\s+", query.strip()) if term]


def _snippet(text: str, terms: list[str], width: int = 90) -> str:
    if not text:
        return ""
    lowered = text.lower()
    position = -1
    matched = ""
    for term in terms:
        found = lowered.find(term.lower())
        if found >= 0 and (position < 0 or found < position):
            position = found
            matched = term
    if position < 0:
        return text[: width * 2].strip()
    start = max(0, position - width // 2)
    end = min(len(text), position + len(matched) + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


def _format_hit(row: sqlite3.Row, terms: list[str]) -> dict:
    page = row["page"]
    return {
        "passage_id": int(row["passage_id"]),
        "paper_id": int(row["paper_id"]),
        "paper_title": row["paper_title"],
        "doi": row["doi"],
        "page": int(page) if page is not None else None,
        "char_start": int(row["char_start"]),
        "char_end": int(row["char_end"]),
        "snippet": _snippet(row["text"] or "", terms),
        "text_sha256": row["text_sha256"],
        "pointer": {
            "passage_id": int(row["passage_id"]),
            "paper_id": int(row["paper_id"]),
            "page": int(page) if page is not None else None,
            "char_start": int(row["char_start"]),
            "char_end": int(row["char_end"]),
        },
    }


SELECT_FIELDS = (
    "SELECT p.id AS passage_id, p.paper_id, p.page, p.char_start, p.char_end, "
    "p.text, p.text_sha256, c.title AS paper_title, pa.doi "
)
JOIN_BASE = (
    "JOIN paper pa ON pa.card_id = p.paper_id "
    "JOIN cards c ON c.id = pa.card_id "
)
SELECT_HIT = (
    SELECT_FIELDS
    + "FROM passage_fts JOIN passage p ON p.id = passage_fts.rowid "
    + JOIN_BASE
)
SELECT_HIT_BASE = SELECT_FIELDS + "FROM passage p " + JOIN_BASE


def _run_fts(
    conn: sqlite3.Connection,
    expression: str,
    *,
    limit: int,
    paper_id: int | None,
) -> list[sqlite3.Row]:
    sql = SELECT_HIT + "WHERE passage_fts MATCH ?"
    params: list = [expression]
    if paper_id is not None:
        sql += " AND p.paper_id = ?"
        params.append(paper_id)
    sql += " ORDER BY bm25(passage_fts) ASC, p.id ASC LIMIT ?"
    params.append(limit)
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _run_like(
    conn: sqlite3.Connection,
    terms: list[str],
    *,
    limit: int,
    paper_id: int | None,
) -> list[sqlite3.Row]:
    if not terms:
        return []
    sql = SELECT_HIT_BASE + "WHERE 1=1 "
    params: list = []
    for term in terms:
        sql += "AND p.text LIKE ? ESCAPE '\\' COLLATE NOCASE "
        params.append(f"%{_escape_like(term)}%")
    if paper_id is not None:
        sql += "AND p.paper_id = ? "
        params.append(paper_id)
    sql += "ORDER BY p.id ASC LIMIT ?"
    params.append(limit)
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def search_passages(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 10,
    paper_id: int | None = None,
) -> list[dict]:
    """段落 FTS5 检索：多词先 AND，无结果退 OR，再退 LIKE；返回论文、页码与片段。"""
    text = (query or "").strip()
    if not text or limit < 1:
        return []
    terms = _query_terms(text)
    fetch_limit = max(limit * 5, 50)
    rows: list[sqlite3.Row] = []
    and_expr = _fts_expr(terms, "AND")
    if and_expr:
        rows = _run_fts(conn, and_expr, limit=fetch_limit, paper_id=paper_id)
    if not rows:
        or_expr = _fts_expr(terms, "OR")
        if or_expr and or_expr != and_expr:
            rows = _run_fts(conn, or_expr, limit=fetch_limit, paper_id=paper_id)
    if not rows:
        rows = _run_like(conn, terms, limit=fetch_limit, paper_id=paper_id)
    return [_format_hit(row, terms) for row in rows[:limit]]


def reading_list_rows(
    conn: sqlite3.Connection,
    *,
    corpus: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    sql = "SELECT * FROM v_library_reading_list"
    params: list = []
    if corpus is not None:
        sql += " WHERE corpus = ?"
        params.append(corpus)
    sql += " ORDER BY card_id"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return [dict(row) for row in conn.execute(sql, params).fetchall()]
