# ruff: noqa: E501
"""知识库（V4）：条目/标签/双向链接、神经嵌入（bge-m3）、FTS5、PDF 页级抽取、Zotero 导入。

红线：条目与向量只存本机 registry.db（gitignore）；不外发；不清洗成假数据。
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from provenio.api import embeddings

KINDS = {"note", "literature", "sop", "paper", "qa", "memo", "home"}
TEXT_CHUNK_CHARS = 1200
TEXT_CHUNK_OVERLAP = 120


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _norm_tags(tags: str) -> str:
    parts = [p.strip() for p in re.split(r"[,，;；\s]+", tags or "") if p.strip()]
    return ",".join(dict.fromkeys(parts))


def _entry_links(conn, entry_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, target_type, target_id, note FROM knowledge_links WHERE entry_id = ? ORDER BY id",
        (entry_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _entry_dict(conn, row) -> dict[str, Any]:
    item = dict(row)
    item.pop("embedding", None)
    item["links"] = _entry_links(conn, int(item["id"]))
    return item


def create_entry(
    conn,
    *,
    kind: str,
    title: str,
    body: str,
    tags: str = "",
    source_path: str = "",
    source_file_id: int | None = None,
    location: str = "",
    links: list[dict[str, Any]] | None = None,
    embedding: bytes | None = None,
) -> dict[str, Any]:
    kind = kind if kind in KINDS else "note"
    now = _now()
    if embedding is None:
        embedding = embeddings.encode_texts([f"{title}\n{body}\n{tags}"], kind="passage")[0]
    cur = conn.execute(
        "INSERT INTO knowledge_entries (kind, title, body, tags, source_path, source_file_id, location, embedding, embedding_dim, embedding_model, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            kind,
            title.strip() or "未命名条目",
            body,
            _norm_tags(tags),
            source_path,
            source_file_id,
            location,
            embedding,
            embeddings.EMBEDDING_DIM,
            embeddings.EMBEDDING_MODEL,
            now,
            now,
        ),
    )
    entry_id = int(cur.lastrowid)
    for link in links or []:
        if link.get("target_type") and link.get("target_id") is not None:
            conn.execute(
                "INSERT INTO knowledge_links (entry_id, target_type, target_id, note, created_at) VALUES (?, ?, ?, ?, ?)",
                (entry_id, str(link["target_type"]), int(link["target_id"]), str(link.get("note") or ""), now),
            )
    conn.commit()
    return get_entry(conn, entry_id)  # type: ignore[return-value]


def encode_entries(entries: list[dict[str, Any]]) -> list[bytes]:
    """只算向量，不碰数据库；调用方应在写事务之外调用。"""
    texts = [f"{e['title']}\n{e['body']}\n{e.get('tags', '')}" for e in entries]
    return embeddings.encode_texts(texts, kind="passage")


def insert_entries(conn, entries: list[dict[str, Any]], vectors: list[bytes]) -> list[int]:
    """写入已算好向量的条目；不提交，事务由调用方掌握。"""
    now = _now()
    ids: list[int] = []
    for item, vector in zip(entries, vectors, strict=True):
        kind = item.get("kind", "note")
        kind = kind if kind in KINDS else "note"
        cur = conn.execute(
            "INSERT INTO knowledge_entries (kind, title, body, tags, source_path, source_file_id, location, embedding, embedding_dim, embedding_model, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kind,
                str(item.get("title") or "未命名条目").strip(),
                item["body"],
                _norm_tags(item.get("tags", "")),
                item.get("source_path", ""),
                item.get("source_file_id"),
                item.get("location", ""),
                vector,
                embeddings.EMBEDDING_DIM,
                embeddings.EMBEDDING_MODEL,
                now,
                now,
            ),
        )
        entry_id = int(cur.lastrowid)
        ids.append(entry_id)
        for link in item.get("links") or []:
            if link.get("target_type") and link.get("target_id") is not None:
                conn.execute(
                    "INSERT INTO knowledge_links (entry_id, target_type, target_id, note, created_at) VALUES (?, ?, ?, ?, ?)",
                    (entry_id, str(link["target_type"]), int(link["target_id"]), str(link.get("note") or ""), now),
                )
    return ids


def create_entries_bulk(conn, entries: list[dict[str, Any]], *, batch_size: int = 32) -> list[int]:
    """批量建档＋批量嵌入，供 PDF/文本/Zotero 导入使用（一次嵌入多条，减少往返）。"""
    ids: list[int] = []
    for start in range(0, len(entries), batch_size):
        batch = entries[start : start + batch_size]
        vectors = encode_entries(batch)
        ids += insert_entries(conn, batch, vectors)
        conn.commit()
    return ids


def get_entry(conn, entry_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (int(entry_id),)).fetchone()
    return _entry_dict(conn, row) if row else None


def update_entry(conn, entry_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (int(entry_id),)).fetchone()
    if row is None:
        return None
    title = str(fields.get("title", row["title"]))
    body = str(fields.get("body", row["body"]))
    tags = _norm_tags(str(fields.get("tags", row["tags"])))
    kind = str(fields.get("kind", row["kind"]))
    kind = kind if kind in KINDS else row["kind"]
    vector = embeddings.encode_texts([f"{title}\n{body}\n{tags}"], kind="passage")[0]
    conn.execute(
        "UPDATE knowledge_entries SET kind=?, title=?, body=?, tags=?, embedding=?, embedding_dim=?, embedding_model=?, updated_at=? WHERE id=?",
        (kind, title, body, tags, vector, embeddings.EMBEDDING_DIM, embeddings.EMBEDDING_MODEL, _now(), int(entry_id)),
    )
    conn.commit()
    return get_entry(conn, entry_id)


def delete_entry(conn, entry_id: int) -> bool:
    cur = conn.execute("DELETE FROM knowledge_entries WHERE id = ?", (int(entry_id),))
    conn.commit()
    return cur.rowcount > 0


def add_link(conn, entry_id: int, *, target_type: str, target_id: int, note: str = "") -> bool:
    if conn.execute("SELECT 1 FROM knowledge_entries WHERE id=?", (int(entry_id),)).fetchone() is None:
        return False
    conn.execute(
        "INSERT INTO knowledge_links (entry_id, target_type, target_id, note, created_at) VALUES (?, ?, ?, ?, ?)",
        (int(entry_id), target_type, int(target_id), note, _now()),
    )
    conn.commit()
    return True


def related_entries(conn, *, file_id: int, task_no: str = "", limit: int = 8) -> list[dict[str, Any]]:
    ids = {
        int(r["entry_id"])
        for r in conn.execute(
            "SELECT entry_id FROM knowledge_links WHERE target_type='hub_file' AND target_id=?",
            (int(file_id),),
        ).fetchall()
    }
    if task_no:
        ids.update(
            int(r["entry_id"])
            for r in conn.execute(
                "SELECT DISTINCT kl.entry_id FROM knowledge_links kl JOIN hub_files hf ON hf.id = kl.target_id "
                "WHERE kl.target_type='hub_file' AND hf.task_no = ? AND hf.task_no != ''",
                (task_no,),
            ).fetchall()
        )
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT * FROM knowledge_entries WHERE id IN ({placeholders}) ORDER BY updated_at DESC, id DESC LIMIT ?",
        [*ids, max(1, min(int(limit), 100))],
    ).fetchall()
    return [_entry_dict(conn, row) for row in rows]


def list_entries(
    conn,
    *,
    q: str = "",
    kind: str = "",
    tag: str = "",
    target_type: str = "",
    target_id: int | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if tag:
        clauses.append("(',' || tags || ',') LIKE ?")
        params.append(f"%,{tag},%")
    if q.strip():
        clauses.append("(title LIKE ? OR body LIKE ? OR tags LIKE ? OR source_path LIKE ?)")
        needle = f"%{q.strip()}%"
        params.extend([needle, needle, needle, needle])
    if target_type and target_id is not None:
        clauses.append("id IN (SELECT entry_id FROM knowledge_links WHERE target_type=? AND target_id=?)")
        params.extend([target_type, int(target_id)])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(conn.execute(f"SELECT COUNT(*) FROM knowledge_entries {where}", params).fetchone()[0])
    rows = conn.execute(
        f"SELECT * FROM knowledge_entries {where} ORDER BY updated_at DESC, id DESC LIMIT ?",
        [*params, max(1, min(int(limit), 500))],
    ).fetchall()
    return {"count": len(rows), "total": total, "items": [_entry_dict(conn, row) for row in rows]}


def stats(conn) -> dict[str, Any]:
    rows = conn.execute("SELECT kind, COUNT(*) AS count FROM knowledge_entries GROUP BY kind").fetchall()
    tags: dict[str, int] = {}
    for row in conn.execute("SELECT tags FROM knowledge_entries").fetchall():
        for tag in (row["tags"] or "").split(","):
            if tag:
                tags[tag] = tags.get(tag, 0) + 1
    model_rows = conn.execute(
        "SELECT COUNT(*) AS n FROM knowledge_entries WHERE embedding_model = ? AND embedding_dim = ?",
        (embeddings.EMBEDDING_MODEL, embeddings.EMBEDDING_DIM),
    ).fetchone()
    return {
        "entries": int(conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()[0]),
        "links": int(conn.execute("SELECT COUNT(*) FROM knowledge_links").fetchone()[0]),
        "by_kind": {row["kind"]: int(row["count"]) for row in rows},
        "tags": sorted(tags.items(), key=lambda kv: (-kv[1], kv[0]))[:40],
        "embedding_model": embeddings.EMBEDDING_MODEL,
        "embedding_dim": embeddings.EMBEDDING_DIM,
        "embedding_up_to_date": int(model_rows["n"]) if model_rows else 0,
    }


def reindex_embeddings(conn, *, force: bool = False, batch_size: int = 32) -> dict[str, Any]:
    """为旧哈希向量/缺失向量条目重算神经嵌入（保留条目 ID 与链接）。"""
    clauses = "embedding IS NULL OR embedding_dim != ? OR embedding_model != ?"
    params: list[Any] = [embeddings.EMBEDDING_DIM, embeddings.EMBEDDING_MODEL]
    if force:
        clauses = "1=1"
        params = []
    rows = conn.execute(
        f"SELECT id, title, body, tags FROM knowledge_entries WHERE {clauses} ORDER BY id", params
    ).fetchall()
    updated = 0
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        vectors = embeddings.encode_texts(
            [f"{r['title']}\n{r['body']}\n{r['tags']}" for r in batch], kind="passage"
        )
        for row, vector in zip(batch, vectors, strict=False):
            conn.execute(
                "UPDATE knowledge_entries SET embedding=?, embedding_dim=?, embedding_model=?, updated_at=? WHERE id=?",
                (vector, embeddings.EMBEDDING_DIM, embeddings.EMBEDDING_MODEL, _now(), int(row["id"])),
            )
            updated += 1
        conn.commit()
    return {"reindexed": updated, "remaining": 0 if force else max(0, len(rows) - updated), "model": embeddings.EMBEDDING_MODEL}


def _existing_source_paths(conn) -> set[str]:
    return {
        r["source_path"]
        for r in conn.execute("SELECT DISTINCT source_path FROM knowledge_entries WHERE source_path != ''").fetchall()
    }


def _chunk_text_lines(text: str) -> list[tuple[str, str]]:
    """按行号切片，返回 [(片段文本, '第a–b行')]。"""
    lines = text.splitlines()
    if not lines:
        return []
    chunks: list[tuple[str, str]] = []
    start = 0
    while start < len(lines):
        end = start
        size = 0
        while end < len(lines) and (size < TEXT_CHUNK_CHARS or end == start):
            size += len(lines[end]) + 1
            end += 1
        body = "\n".join(lines[start:end]).strip()
        if body:
            chunks.append((body, f"第{start + 1}–{end}行"))
        if end >= len(lines):
            break
        start = max(end - 2, start + 1)
    return chunks


def _chunk_long_text(text: str, base_location: str, chars: int = 1800) -> list[tuple[str, str]]:
    if len(text) <= chars:
        return [(text, base_location)]
    parts: list[tuple[str, str]] = []
    for idx, start in enumerate(range(0, len(text), chars), start=1):
        piece = text[start : start + chars].strip()
        if piece:
            parts.append((piece, f"{base_location}·片段{idx}"))
    return parts


def extract_pdf_pages(path: Path, *, max_pages: int | None = None) -> list[str]:
    """逐页抽取 PDF 文本（只读）；返回与页数等长的文本列表。"""
    from provenio.adapters.pdf import extract_pdf

    extracted = extract_pdf(path, max_pages=max_pages or 10000)
    return [p.strip() for p in extracted.pages]


def _extract_docx(path: Path) -> str:
    try:
        import docx2txt

        return str(docx2txt.process(str(path)) or "")
    except Exception:
        return ""


def import_hub_notes(
    conn,
    *,
    max_files: int | None = None,
    max_pages: int | None = None,
    batch_size: int = 32,
) -> dict[str, Any]:
    """把台账里的笔记/文献/稿件只读解析进本机知识库：PDF 逐页建档（页级可检索），文本按行切片。"""
    started = time.monotonic()
    scan = conn.execute("SELECT id FROM hub_scans ORDER BY id DESC LIMIT 1").fetchone()
    if scan is None:
        return {"imported": 0, "entries": 0, "considered": 0, "skipped_existing": 0, "skipped_large": 0, "skipped_unsupported": 0}
    rows = conn.execute(
        "SELECT id, rel_path, abs_path, name, category, ext, size_bytes, task_no FROM hub_files "
        "WHERE scan_id = ? AND category IN ('笔记与问答', '文献', '稿件') "
        "AND ext IN ('.md', '.markdown', '.txt', '.tex', '.docx', '.pdf') ORDER BY category, rel_path",
        (int(scan["id"]),),
    ).fetchall()
    existing = _existing_source_paths(conn)
    imported_files = 0
    imported_entries = 0
    existing_skips = 0
    skipped_large = 0
    skipped_unsupported = 0
    pdf_pages_total = 0
    pdf_pages_with_text = 0
    pdf_docs = 0
    for row in rows:
        if max_files is not None and imported_files + existing_skips >= max_files:
            break
        rel_path = row["rel_path"]
        if rel_path in existing:
            existing_skips += 1
            continue
        path = Path(row["abs_path"])
        if not path.is_file():
            skipped_unsupported += 1
            continue
        ext = row["ext"].lower()
        kind = {"笔记与问答": "note", "文献": "literature", "稿件": "paper"}.get(row["category"], "note")
        tags = ",".join(t for t in (row["category"], row["task_no"] or "") if t)
        source_link = [{"target_type": "hub_file", "target_id": int(row["id"]), "note": f"来源文件：{rel_path}"}]
        entries: list[dict[str, Any]] = []
        if ext == ".pdf":
            if int(row["size_bytes"] or 0) > 200 * 1024 * 1024:
                skipped_large += 1
                continue
            try:
                pages = extract_pdf_pages(path, max_pages=max_pages)
            except Exception:
                pages = []
            pdf_docs += 1
            pdf_pages_total += len(pages)
            for page_no, page_text in enumerate(pages, start=1):
                if not page_text.strip():
                    continue
                pdf_pages_with_text += 1
                location = f"第{page_no}页"
                for body, loc in _chunk_long_text(page_text, location):
                    entries.append(
                        {
                            "kind": kind,
                            "title": f"{path.stem} · 第{page_no}页",
                            "body": body,
                            "tags": tags,
                            "source_path": rel_path,
                            "source_file_id": int(row["id"]),
                            "location": loc,
                            "links": source_link,
                        }
                    )
        elif ext == ".docx":
            if int(row["size_bytes"] or 0) > 50 * 1024 * 1024:
                skipped_large += 1
                continue
            text = _extract_docx(path)
            for body, loc in _chunk_text_lines(text):
                entries.append(
                    {
                        "kind": kind,
                        "title": path.stem,
                        "body": body,
                        "tags": tags,
                        "source_path": rel_path,
                        "source_file_id": int(row["id"]),
                        "location": loc,
                        "links": source_link,
                    }
                )
        else:
            if int(row["size_bytes"] or 0) > 5 * 1024 * 1024:
                skipped_large += 1
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                skipped_unsupported += 1
                continue
            for body, loc in _chunk_text_lines(text):
                entries.append(
                    {
                        "kind": kind,
                        "title": path.stem,
                        "body": body,
                        "tags": tags,
                        "source_path": rel_path,
                        "source_file_id": int(row["id"]),
                        "location": loc,
                        "links": source_link,
                    }
                )
        if not entries:
            skipped_unsupported += 1
            continue
        create_entries_bulk(conn, entries, batch_size=batch_size)
        imported_files += 1
        imported_entries += len(entries)
        existing.add(rel_path)
    duration_ms = int((time.monotonic() - started) * 1000)
    return {
        "imported": imported_files,
        "entries": imported_entries,
        "considered": len(rows),
        "skipped_existing": existing_skips,
        "skipped_large": skipped_large,
        "skipped_unsupported": skipped_unsupported,
        "pdf_docs": pdf_docs,
        "pdf_pages_total": pdf_pages_total,
        "pdf_pages_with_text": pdf_pages_with_text,
        "pdf_parse_success_rate": round(pdf_pages_with_text / pdf_pages_total, 4) if pdf_pages_total else None,
        "duration_ms": duration_ms,
        "embedding_model": embeddings.EMBEDDING_MODEL,
    }


def _clean_meta(item: dict[str, Any]) -> tuple[str, str, str, str, list[str]]:
    title = str(item.get("title") or "未命名文献").strip()
    abstract = str(item.get("abstract") or item.get("abstractNote") or "").strip()
    year = str(item.get("year") or item.get("issued") or "").strip()
    venue = str(item.get("venue") or item.get("publication") or item.get("container-title") or "").strip()
    authors = item.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    meta_lines = [f"标题：{title}"]
    if authors:
        meta_lines.append("作者：" + "、".join(str(a) for a in authors if a))
    if year:
        meta_lines.append(f"年份：{year}")
    if venue:
        meta_lines.append(f"出处：{venue}")
    for key, label in (("doi", "DOI"), ("url", "URL"), ("item_type", "类型")):
        if item.get(key):
            meta_lines.append(f"{label}：{item[key]}")
    body = "\n".join(meta_lines) + (f"\n\n摘要：{abstract}" if abstract else "")
    notes = str(item.get("notes") or "").strip()
    if notes:
        body += f"\n\n笔记：{notes}"
    tags = _norm_tags(str(item.get("tags") or ""))
    return title, body, tags, str(item.get("key") or item.get("id") or ""), meta_lines


def _parse_bibtex(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for match in re.finditer(r"@(\w+)\s*\{\s*([^,]+),(.*?)\n\}", text, re.S):
        kind, key, fields_text = match.groups()
        if kind.lower() in {"comment", "preamble", "string"}:
            continue
        fields: dict[str, str] = {"key": key.strip(), "item_type": kind.lower()}
        for fm in re.finditer(r"(\w+)\s*=\s*[{\"](.*?)[}\"],?\s*(?=\n\s*\w+\s*=|\Z)", fields_text, re.S):
            fields[fm.group(1).lower()] = re.sub(r"\s+", " ", fm.group(2)).strip()
        fields["title"] = fields.get("title", "")
        fields["abstract"] = fields.get("abstract", "")
        fields["year"] = fields.get("year", "")
        fields["venue"] = fields.get("journal") or fields.get("booktitle") or ""
        fields["authors"] = fields.get("author", "").replace(" and ", "; ")
        fields["doi"] = fields.get("doi", "")
        fields["tags"] = fields.get("keywords", "zotero,文献")
        items.append(fields)
    return items


def import_zotero(
    conn,
    *,
    path: str = "",
    content: str = "",
    fmt: str = "auto",
    batch_size: int = 32,
) -> dict[str, Any]:
    """从 Zotero 导入文献：支持 zotero.sqlite（只读）、CSL JSON、BibTeX 文件/文本。"""
    raw_items: list[dict[str, Any]] = []
    resolved_fmt = fmt.lower().strip()
    source_file = Path(path).expanduser() if path else None
    if source_file is not None:
        if not source_file.is_file():
            raise FileNotFoundError(f"Zotero 来源不存在：{source_file}")
        if resolved_fmt == "auto":
            suffix = source_file.suffix.lower()
            if suffix in (".sqlite", ".db"):
                resolved_fmt = "sqlite"
            elif suffix in (".json", ".csljson"):
                resolved_fmt = "csljson"
            elif suffix in (".bib", ".bibtex"):
                resolved_fmt = "bibtex"
            else:
                resolved_fmt = "csljson"
    elif not resolved_fmt or resolved_fmt == "auto":
        resolved_fmt = "csljson"
    if resolved_fmt == "sqlite":
        if source_file is None:
            raise ValueError("sqlite 导入需要 path")
        uri = f"file:{source_file.resolve()}?mode=ro"
        zconn = sqlite3.connect(uri, uri=True)
        zconn.row_factory = sqlite3.Row
        try:
            item_fields: dict[int, dict[str, str]] = {}
            if _table_exists(zconn, "deletedItems"):
                item_rows = zconn.execute(
                    "SELECT i.itemID, i.itemTypeID, i.key FROM items i WHERE i.itemID NOT IN (SELECT itemID FROM deletedItems)"
                ).fetchall()
            else:
                item_rows = zconn.execute("SELECT itemID, itemTypeID, key FROM items").fetchall()
            for row in item_rows:
                item_fields[int(row["itemID"])] = {"key": row["key"]}
                item_fields[int(row["itemID"])]["item_type_id"] = str(row["itemTypeID"])
            for row in zconn.execute(
                "SELECT d.itemID, f.fieldName, v.value FROM itemData d JOIN fields f ON f.fieldID=d.fieldID JOIN itemDataValues v ON v.valueID=d.valueID"
            ).fetchall():
                if int(row["itemID"]) in item_fields:
                    item_fields[int(row["itemID"])][row["fieldName"]] = str(row["value"])
            tags_map: dict[int, list[str]] = {}
            for row in zconn.execute(
                "SELECT it.itemID, t.name FROM itemTags it JOIN tags t ON t.tagID=it.tagID"
            ).fetchall():
                tags_map.setdefault(int(row["itemID"]), []).append(str(row["name"]))
            notes_map: dict[int, list[str]] = {}
            if _table_exists(zconn, "itemNotes"):
                for row in zconn.execute("SELECT itemID, note FROM itemNotes").fetchall():
                    notes_map.setdefault(int(row["itemID"]), []).append(re.sub(r"<[^>]+>", " ", str(row["note"] or "")).strip())
            types = {}
            if _table_exists(zconn, "itemTypes"):
                types = {int(r["itemTypeID"]): str(r["typeName"]) for r in zconn.execute("SELECT itemTypeID, typeName FROM itemTypes").fetchall()}
            for item_id, item in item_fields.items():
                item_type = types.get(int(item.get("item_type_id", 0)), "")
                if item_type in {"attachment", "note", "annotation"}:
                    continue
                authors: list[str] = []
                if _table_exists(zconn, "itemCreators") and _table_exists(zconn, "creators"):
                    for cr in zconn.execute(
                        "SELECT c.firstName, c.lastName FROM itemCreators ic JOIN creators c ON c.creatorID=ic.creatorID WHERE ic.itemID=?",
                        (item_id,),
                    ).fetchall():
                        authors.append((f"{cr['lastName'] or ''}{cr['firstName'] or ''}").strip())
                raw_items.append(
                    {
                        "key": item.get("key", str(item_id)),
                        "item_type": item_type,
                        "title": item.get("title", ""),
                        "abstract": item.get("abstractNote", ""),
                        "year": (item.get("date") or "")[:4],
                        "venue": item.get("publicationTitle") or item.get("proceedingsTitle") or "",
                        "doi": item.get("DOI", ""),
                        "url": item.get("url", ""),
                        "authors": authors,
                        "tags": ",".join(tags_map.get(item_id, []) + ["zotero"]),
                        "notes": "\n".join(notes_map.get(item_id, [])),
                    }
                )
        finally:
            zconn.close()
    else:
        text = content
        if source_file is not None and not text:
            text = source_file.read_text(encoding="utf-8", errors="ignore")
        if resolved_fmt == "bibtex":
            raw_items = _parse_bibtex(text)
        else:
            data = json.loads(text or "[]")
            if isinstance(data, dict):
                data = data.get("items") if isinstance(data.get("items"), list) else [data]
            for idx, item in enumerate(data or []):
                if not isinstance(item, dict):
                    continue
                issued = item.get("issued") or {}
                year = ""
                if isinstance(issued, dict):
                    parts = issued.get("date-parts") or []
                    if parts and parts[0]:
                        year = str(parts[0][0])
                authors = []
                for a in item.get("author") or []:
                    if isinstance(a, dict):
                        authors.append(f"{a.get('family', '')}{a.get('given', '')}".strip() or str(a.get("literal", "")))
                    else:
                        authors.append(str(a))
                tags_raw = item.get("keyword") or item.get("tags") or ""
                if isinstance(tags_raw, list):
                    tags_raw = ",".join(str(t.get("name") if isinstance(t, dict) else t) for t in tags_raw)
                raw_items.append(
                    {
                        "key": str(item.get("id") or f"csl-{idx + 1}"),
                        "item_type": item.get("type", ""),
                        "title": item.get("title", ""),
                        "abstract": item.get("abstract", ""),
                        "year": year,
                        "venue": item.get("container-title", ""),
                        "doi": item.get("DOI", ""),
                        "url": item.get("URL", ""),
                        "authors": authors,
                        "tags": ",".join(x for x in [str(tags_raw), "zotero"] if x),
                        "notes": item.get("note", "") if isinstance(item.get("note"), str) else "",
                    }
                )
    existing = _existing_source_paths(conn)
    entries: list[dict[str, Any]] = []
    skipped = 0
    for item in raw_items:
        title, body, tags, key, _meta = _clean_meta(item)
        source_path = f"zotero:{key}" if key else f"zotero:{title[:60]}"
        if source_path in existing:
            skipped += 1
            continue
        existing.add(source_path)
        entries.append(
            {
                "kind": "literature",
                "title": title,
                "body": body,
                "tags": tags if tags else "zotero",
                "source_path": source_path,
                "location": "Zotero 条目",
            }
        )
    ids = create_entries_bulk(conn, entries, batch_size=batch_size)
    return {
        "format": resolved_fmt,
        "parsed": len(raw_items),
        "imported": len(ids),
        "skipped_existing": skipped,
        "entry_ids": ids[:20],
    }


def _table_exists(conn, name: str) -> bool:
    try:
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
    except Exception:
        return False


# Re-export QA helpers for callers & benchmark scripts
from provenio.api.qa_ops import ask, retrieve  # noqa: E402, F401
