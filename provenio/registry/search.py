"""全文检索：FTS5 trigram（>=3 字）与二元切分（1–2 字），状态与时间加权排序。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from provenio.registry.assets_index import search_assets
from provenio.registry.repository import make_bigrams

STATUS_WEIGHT = {
    "final": 3.0,
    "draft": 2.0,
    "unclaimed": 1.0,
    "exploratory": 0.5,
    "preset": 0.5,
    "superseded": 0.2,
}


def _quote(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def _bigram_expr(query: str) -> str | None:
    chars = [c for c in query if not c.isspace()]
    if not chars:
        return None
    if len(chars) == 1:
        ch = chars[0]
        if ch in '"*()^:-':
            return None
        return f"{ch}*"
    tokens = make_bigrams("".join(chars)).split()
    if not tokens:
        return None
    return " AND ".join(_quote(tok) for tok in tokens)


def _recency_score(updated_at: str | None) -> float:
    if not updated_at:
        return 0.0
    try:
        dt = datetime.fromisoformat(updated_at)
    except ValueError:
        try:
            dt = datetime.strptime(updated_at, "%Y-%m-%d")
        except ValueError:
            return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    age_days = max(0.0, (datetime.now(UTC) - dt).total_seconds() / 86400.0)
    # 10 年内线性衰减到 0；同状态内越新越靠前
    return max(0.0, 1.0 - age_days / 3650.0)


def _find_position(text: str, query: str) -> int:
    """在文本中定位关键词（先精确匹配，再忽略大小写匹配）。"""
    position = text.find(query)
    if position >= 0:
        return position
    return text.lower().find(query.lower())


def _snippet(text: str, query: str, width: int = 70) -> str:
    if not text:
        return ""
    position = _find_position(text, query)
    if position < 0:
        return text[: width * 2]
    start = max(0, position - width // 2)
    end = min(len(text), position + len(query) + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end]}{suffix}"


def _snippet_for(summary: str, body: str, query: str, width: int = 70) -> str:
    """展示层片段：关键词不在 summary 时，改从 body 截取含关键词的窗口。

    只影响片段展示，不改变命中判定、排序与检索范围。
    """
    terms = [term for term in query.split() if term] or [query]
    for term in terms:
        if summary and _find_position(summary, term) >= 0:
            return _snippet(summary, term, width)
    for term in terms:
        if body and _find_position(body, term) >= 0:
            return _snippet(body, term, width)
    return _snippet(summary or body, terms[0], width)


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 20,
    project_id: int | None = None,
) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []
    chars = [c for c in q if not c.isspace()]
    use_bigram = len(chars) <= 2
    table = "docs_bigram" if use_bigram else "docs_fts"
    match_expr = _bigram_expr(q) if use_bigram else _quote(q)
    if not match_expr:
        return []

    sql = (
        f"SELECT c.id AS card_id, c.project_id, c.kind, c.title, c.summary, c.body, "
        f"c.status, c.source_path, c.updated_at, c.thesis_ref, "
        f"bm25({table}) AS bm25_score "
        f"FROM {table} JOIN cards c ON c.id = {table}.rowid "
        f"WHERE {table} MATCH ?"
    )
    params: list = [match_expr]
    if kind:
        sql += " AND c.kind = ?"
        params.append(kind)
    if status:
        sql += " AND c.status = ?"
        params.append(status)
    if project_id is not None:
        sql += " AND c.project_id = ?"
        params.append(project_id)
    sql += " LIMIT ?"
    params.append(max(limit * 5, 50))
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []

    results: list[dict] = []
    for row in rows:
        status_weight = STATUS_WEIGHT.get(row["status"], 0.0)
        recency = _recency_score(row["updated_at"])
        relevance = max(0.0, -float(row["bm25_score"]))
        score = status_weight * 10.0 + recency * 2.0 + relevance
        results.append(
            {
                "card_id": int(row["card_id"]),
                "project_id": int(row["project_id"]),
                "kind": row["kind"],
                "title": row["title"],
                "summary": row["summary"],
                "snippet": _snippet_for(row["summary"] or "", row["body"] or "", q),
                "status": row["status"],
                "source_path": row["source_path"],
                "path": row["source_path"],
                "result_type": "card",
                "updated_at": row["updated_at"],
                "thesis_ref": row["thesis_ref"],
                "score": round(score, 6),
                "matched_table": table,
            }
        )
    results.sort(key=lambda r: (-r["score"], -int(r["card_id"])))
    file_results = search_assets(
        conn, q, limit=limit, project_id=project_id, kind=kind
    )
    merged = results + file_results
    merged.sort(key=lambda r: (-r["score"], 0 if r.get("result_type") == "card" else 1))
    return merged[:limit]
