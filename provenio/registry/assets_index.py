"""资产检索索引（TL2 B 类）：资产文件名与相对路径进入检索，与卡片并列返回。

资产本身不是卡片（没有标题/摘要），因此结果行里 `title` 只放文件名、
`summary`/`snippet` 留空，路径放在 `path` 与 `rel_path` 字段，由界面与导出直接展示。
"""

from __future__ import annotations

import sqlite3

from provenio.registry.repository import make_bigrams


def asset_name(rel_path: str) -> str:
    """取相对路径的最后一段作为文件名。"""
    return rel_path.replace("\\", "/").rsplit("/", 1)[-1]


def asset_bigram_text(rel_path: str) -> str:
    """为 1–2 字查询准备二元切分文本（文件名 + 相对路径）。"""
    name = asset_name(rel_path)
    return " ".join(part for part in (make_bigrams(name), make_bigrams(rel_path)) if part)


def index_asset(conn: sqlite3.Connection, *, asset_id: int, rel_path: str) -> None:
    """把一条资产写入两套资产索引（trigram 与二元表）。"""
    conn.execute("DELETE FROM assets_fts WHERE rowid=?", (asset_id,))
    conn.execute("DELETE FROM assets_bigram WHERE rowid=?", (asset_id,))
    conn.execute(
        "INSERT INTO assets_fts(rowid, name, rel_path) VALUES (?, ?, ?)",
        (asset_id, asset_name(rel_path), rel_path),
    )
    conn.execute(
        "INSERT INTO assets_bigram(rowid, bigram_text) VALUES (?, ?)",
        (asset_id, asset_bigram_text(rel_path)),
    )


def remove_asset(conn: sqlite3.Connection, *, asset_id: int) -> None:
    conn.execute("DELETE FROM assets_fts WHERE rowid=?", (asset_id,))
    conn.execute("DELETE FROM assets_bigram WHERE rowid=?", (asset_id,))


def ensure_assets_index(conn: sqlite3.Connection) -> int:
    """补齐历史资产的 name/bigram_text 与索引（幂等，返回补齐条数）。"""
    total = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    indexed = conn.execute("SELECT COUNT(*) FROM assets_fts").fetchone()[0]
    if indexed >= total:
        return 0
    rows = conn.execute(
        "SELECT id, rel_path FROM assets WHERE id NOT IN (SELECT rowid FROM assets_fts)"
    ).fetchall()
    for row in rows:
        rel_path = row["rel_path"]
        conn.execute(
            "UPDATE assets SET name=?, bigram_text=? WHERE id=?",
            (asset_name(rel_path), asset_bigram_text(rel_path), row["id"]),
        )
        index_asset(conn, asset_id=int(row["id"]), rel_path=rel_path)
    conn.commit()
    return len(rows)


def _quote(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def search_assets(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 20,
    project_id: int | None = None,
    kind: str | None = None,
) -> list[dict]:
    """按文件名/相对路径检索资产，返回可直接展示的结果行。"""
    text = (query or "").strip()
    if not text or limit < 1:
        return []
    chars = [char for char in text if not char.isspace()]
    use_bigram = len(chars) <= 2
    table = "assets_bigram" if use_bigram else "assets_fts"
    if use_bigram:
        tokens = make_bigrams("".join(chars)).split()
        expression = " AND ".join(_quote(token) for token in tokens) if tokens else None
    else:
        expression = _quote(text)
    if not expression:
        return []
    sql = (
        "SELECT a.id AS asset_id, a.project_id, a.rel_path, a.path, a.kind, a.size, a.mtime, "
        f"bm25({table}) AS rank "
        f"FROM {table} JOIN assets a ON a.id = {table}.rowid "
        f"WHERE {table} MATCH ?"
    )
    params: list = [expression]
    if project_id is not None:
        sql += " AND a.project_id = ?"
        params.append(project_id)
    if kind:
        sql += " AND a.kind = ?"
        params.append(kind)
    sql += " ORDER BY rank ASC, a.id ASC LIMIT ?"
    params.append(max(limit * 5, 50))
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []
    results: list[dict] = []
    for row in rows:
        name = asset_name(row["rel_path"])
        results.append(
            {
                "asset_id": int(row["asset_id"]),
                "project_id": int(row["project_id"]),
                "result_type": "file",
                "kind": row["kind"],
                "title": name,
                "summary": "",
                "snippet": "",
                "name": name,
                "rel_path": row["rel_path"],
                "path": row["path"],
                "size": row["size"],
                "mtime": row["mtime"],
                "score": round(max(0.0, -float(row["rank"])), 6),
                "matched_table": table,
            }
        )
    return results[:limit]
