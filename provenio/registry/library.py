"""文献库登记与去重（TL1.2）：DOI 识别、PDF SHA-256、重复检测与卡片写入。"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from provenio.registry.repository import now_iso, reindex_card, upsert_card

DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*[:=]\s*)", re.IGNORECASE)
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
DOI_FIND_RE = re.compile(r"10\.\d{4,9}/[A-Za-z0-9._;()/:<>+\[\]-]+")
TRAILING_PUNCT = ".,;:'\"”’、。，；：！？)]}>》】"


@dataclass(frozen=True)
class PaperRegistration:
    card_id: int
    created: bool
    duplicate_of: int | None
    doi: str | None


def normalize_doi(raw: str | None) -> str | None:
    """归一化单个 DOI：去前缀、合并断行、去尾部标点并小写化；非法返回 None。"""
    if not raw:
        return None
    text = unicodedata.normalize("NFKC", raw).replace("\u00ad", "")
    text = re.sub(r"-\s*\n\s*", "", text)
    text = re.sub(r"/\s*\n\s*", "/", text)
    text = text.strip()
    text = DOI_PREFIX_RE.sub("", text)
    text = text.strip()
    while text and text[-1] in TRAILING_PUNCT:
        if text[-1] == ")" and text.count("(") >= text.count(")"):
            break
        text = text[:-1]
    text = text.lower()
    return text if DOI_RE.match(text) else None


def extract_dois(text: str | None) -> list[str]:
    """从首页文本中提取去重后的 DOI，容忍前缀、换行断点与尾部标点。"""
    if not text:
        return []
    value = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    value = re.sub(r"-\s*\n\s*", "", value)
    value = re.sub(r"/\s*\n\s*", "/", value)
    found: list[str] = []
    for match in DOI_FIND_RE.finditer(value):
        doi = normalize_doi(match.group(0))
        if doi and doi not in found:
            found.append(doi)
    return found


def normalize_title(title: str | None) -> str:
    if not title:
        return ""
    value = unicodedata.normalize("NFKC", title).casefold()
    value = re.sub(r"\s+", " ", value).strip()
    return re.sub(r"[.,;:!?。，；：！？]+$", "", value).strip()


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicate(
    conn: sqlite3.Connection,
    *,
    doi: str | None,
    title: str | None,
    year: int | None,
    corpus: str = "public",
) -> int | None:
    """按 DOI（优先）或归一化标题＋年份在同一语料内查找重复文献卡。"""
    if doi:
        row = conn.execute(
            "SELECT card_id FROM paper WHERE corpus=? AND doi=? ORDER BY card_id LIMIT 1",
            (corpus, normalize_doi(doi)),
        ).fetchone()
        if row is not None:
            return int(row["card_id"])
    normalized = normalize_title(title)
    if normalized and year is not None:
        rows = conn.execute(
            "SELECT p.card_id, p.title AS paper_title, c.title AS card_title "
            "FROM paper p JOIN cards c ON c.id = p.card_id "
            "WHERE p.corpus=? AND p.year=? ORDER BY p.card_id",
            (corpus, year),
        ).fetchall()
        for row in rows:
            if normalized in {
                normalize_title(row["paper_title"]),
                normalize_title(row["card_title"]),
            }:
                return int(row["card_id"])
    return None


def _find_by_sha256(
    conn: sqlite3.Connection, *, pdf_sha256: str, corpus: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT card_id, doi FROM paper WHERE corpus=? AND pdf_sha256=? "
        "ORDER BY card_id LIMIT 1",
        (corpus, pdf_sha256),
    ).fetchone()


def _link_duplicate(
    conn: sqlite3.Connection, *, existing_card_id: int, pdf_path: str, now: str
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO links(src_type, src_id, dst_type, dst_id, rel, created_at) "
        "VALUES ('paper', ?, 'file', ?, 'uses', ?)",
        (str(existing_card_id), pdf_path, now),
    )
    conn.commit()


def register_pdf(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    pdf_path: str,
    corpus: str = "public",
    created_by: str = "importer",
    first_page_text: str = "",
    title_hint: str | None = None,
    year_hint: int | None = None,
) -> PaperRegistration:
    """登记一份文献文件；重复时返回已有卡片且不新建第二张卡。"""
    if corpus not in {"public", "private"}:
        raise ValueError(f"未知语料: {corpus}")
    path = Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(pdf_path)

    sha = file_sha256(path)
    dois = extract_dois(first_page_text)
    doi = dois[0] if dois else None
    title = (title_hint or path.stem).strip()
    now = datetime.now(UTC).isoformat(timespec="seconds")

    sha_row = _find_by_sha256(conn, pdf_sha256=sha, corpus=corpus)
    if sha_row is not None:
        existing = int(sha_row["card_id"])
        _link_duplicate(conn, existing_card_id=existing, pdf_path=pdf_path, now=now)
        return PaperRegistration(
            card_id=existing,
            created=False,
            duplicate_of=existing,
            doi=sha_row["doi"] or doi,
        )
    duplicate = find_duplicate(
        conn, doi=doi, title=title_hint, year=year_hint, corpus=corpus
    )
    if duplicate is not None:
        _link_duplicate(conn, existing_card_id=duplicate, pdf_path=pdf_path, now=now)
        row = conn.execute("SELECT doi FROM paper WHERE card_id=?", (duplicate,)).fetchone()
        return PaperRegistration(
            card_id=duplicate,
            created=False,
            duplicate_of=duplicate,
            doi=(row["doi"] if row is not None else None) or doi,
        )

    card_id = upsert_card(
        conn,
        project_id,
        kind="paper",
        title=title,
        created_by=created_by,
        source_path=pdf_path,
        extra={"title_source": "hint" if title_hint else "filename"},
    )
    conn.execute(
        "UPDATE cards SET source_ref=? WHERE id=?",
        (f"paper:{card_id}", card_id),
    )
    conn.execute(
        "INSERT INTO paper(card_id, doi, title, year, pdf_path, pdf_sha256, corpus, "
        "meta_source, source_status_json, notice_status, extra_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, '', '{}', 'unchecked', '{}')",
        (card_id, doi, title, year_hint, pdf_path, sha, corpus),
    )
    conn.commit()
    return PaperRegistration(card_id=card_id, created=True, duplicate_of=None, doi=doi)


NOTICE_ORDER = ("retracted", "concern", "corrected")
NOTICE_EXPORT_TEXT = {
    "retracted": "已检出撤稿通知",
    "corrected": "已检出更正通知",
    "concern": "已检出关注声明",
}


def derive_notice_status(sources: dict) -> tuple[str, str | None]:
    """按 retracted > concern > corrected 推导通知状态；全部失败返回 unchecked。"""
    found: set[str] = set()
    times: list[str] = []
    has_ok = False
    if isinstance(sources, dict):
        for entry in sources.values():
            if not isinstance(entry, dict):
                continue
            notice = str(entry.get("notice") or "").lower()
            if notice in NOTICE_ORDER:
                found.add(notice)
            if entry.get("status") == "ok":
                has_ok = True
            checked = entry.get("checked_at")
            if isinstance(checked, str) and checked.strip():
                times.append(checked.strip())
    checked_at = max(times) if times else None
    for status in NOTICE_ORDER:
        if status in found:
            return status, checked_at
    if has_ok:
        return "none_found", checked_at
    return "unchecked", None


def notice_export_text(status: str, checked_at: str | None) -> str:
    """导出与界面统一文案；none_found 不得写成"已核验无问题"。"""
    if status == "none_found":
        return f"未检出通知（检索时间：{checked_at or '未知'}）"
    if status in NOTICE_EXPORT_TEXT:
        return NOTICE_EXPORT_TEXT[status]
    return "未核验（尚未成功查询）"


def get_paper_notice(conn: sqlite3.Connection, *, paper_id: int) -> dict | None:
    """返回单篇文献的通知状态、核验时间与统一文案。"""
    row = conn.execute(
        "SELECT notice_status, notice_checked_at FROM paper WHERE card_id=?", (paper_id,)
    ).fetchone()
    if row is None:
        return None
    status = str(row["notice_status"])
    checked_at = row["notice_checked_at"]
    return {
        "status": status,
        "checked_at": checked_at,
        "text": notice_export_text(status, checked_at),
    }


def export_notice_rows(conn: sqlite3.Connection, *, corpus: str | None = None) -> list[dict]:
    """导出文献通知行；通知字段一律经过 notice_export_text。"""
    sql = (
        "SELECT p.card_id, c.title, p.doi, p.corpus, p.notice_status, p.notice_checked_at "
        "FROM paper p JOIN cards c ON c.id = p.card_id"
    )
    params: list[str] = []
    if corpus is not None:
        sql += " WHERE p.corpus=?"
        params.append(corpus)
    sql += " ORDER BY p.card_id"
    rows: list[dict] = []
    for row in conn.execute(sql, params).fetchall():
        status = str(row["notice_status"])
        checked_at = row["notice_checked_at"]
        rows.append(
            {
                "card_id": int(row["card_id"]),
                "title": row["title"],
                "doi": row["doi"],
                "corpus": row["corpus"],
                "notice_status": status,
                "notice_checked_at": checked_at,
                "notice_text": notice_export_text(status, checked_at),
            }
        )
    return rows


def _load_json_object(raw: str | None) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def apply_literature_result(
    conn: sqlite3.Connection,
    *,
    paper_id: int,
    result: dict,
    fetched_at: str | None = None,
) -> str:
    """把适配器归一化结果写入 paper 与卡片标题，返回新的 notice_status。"""
    row = conn.execute("SELECT * FROM paper WHERE card_id=?", (paper_id,)).fetchone()
    if row is None:
        raise ValueError(f"paper 不存在: {paper_id}")
    sources = result.get("sources")
    if not isinstance(sources, dict):
        sources = {}
    metadata = result.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    checked_at = str(result.get("checked_at") or fetched_at or now_iso())
    fetched = fetched_at or checked_at

    corpus = row["corpus"]
    raw_doi = metadata.get("doi")
    doi = normalize_doi(str(raw_doi)) if raw_doi else None
    stored_doi = normalize_doi(row["doi"]) or row["doi"]
    identity_conflict = bool(result.get("identity_conflict"))
    if doi and stored_doi and stored_doi != doi:
        identity_conflict = True
    if doi is None:
        doi = row["doi"]
    if doi:
        clash = conn.execute(
            "SELECT card_id FROM paper WHERE corpus=? AND doi=? AND card_id<>?",
            (corpus, doi, paper_id),
        ).fetchone()
        if clash is not None:
            identity_conflict = True
            doi = row["doi"]
    title = str(metadata.get("title") or "").strip() or row["title"]
    authors = metadata.get("authors")
    if isinstance(authors, list) and authors:
        authors_json = json.dumps([str(item) for item in authors], ensure_ascii=False)
    else:
        authors_json = row["authors"]
    year = metadata.get("year") if isinstance(metadata.get("year"), int) else row["year"]
    venue = str(metadata.get("venue") or "").strip() or row["venue"]
    pmid = str(metadata.get("pmid") or "").strip() or row["pmid"]

    meta_source = "+".join(
        str(name)
        for name, entry in sources.items()
        if isinstance(entry, dict) and entry.get("status") == "ok"
    )
    status_payload = {
        "checked_at": checked_at,
        "identity_conflict": identity_conflict,
        "notice_scope": str(result.get("notice_scope") or ""),
        "sources": sources,
    }
    notice_status, notice_checked_at = derive_notice_status(sources)
    conn.execute(
        "UPDATE paper SET doi=?, pmid=?, title=?, authors=?, year=?, venue=?, "
        "meta_source=?, meta_fetched_at=?, source_status_json=?, "
        "notice_status=?, notice_checked_at=? WHERE card_id=?",
        (
            doi,
            pmid,
            title,
            authors_json,
            year,
            venue,
            meta_source,
            fetched,
            json.dumps(status_payload, ensure_ascii=False, sort_keys=True),
            notice_status,
            notice_checked_at,
            paper_id,
        ),
    )
    card = conn.execute(
        "SELECT title, summary, body, extra_json FROM cards WHERE id=?", (paper_id,)
    ).fetchone()
    if card is not None and card["title"] != title:
        extra = _load_json_object(card["extra_json"])
        extra["title_source"] = "metadata"
        conn.execute(
            "UPDATE cards SET title=?, updated_at=?, extra_json=? WHERE id=?",
            (
                title,
                fetched,
                json.dumps(extra, ensure_ascii=False, sort_keys=True),
                paper_id,
            ),
        )
        reindex_card(conn, paper_id, title, card["summary"], card["body"])
    conn.commit()
    return notice_status
