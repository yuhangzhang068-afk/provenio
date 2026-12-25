"""稿件引用逐条核验：从稿件抽取引用、匹配文献库段落、接收 外部核验脚本结果。

不内置任何模型调用；只提供请求包与结果存储接口。文献库（paper/passage）与研究语料（cards）
是独立表，互不写入。
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BRACKET_RE = re.compile(r"\[(\d+(?:\s*[,，\-–—]\s*\d+)*)\]")
AUTHOR_YEAR_RE = re.compile(r"([A-Z][A-Za-z'\-]+(?:\s+et\s+al\.)?)[,，]?\s*\(?(19|20\d{2})\)?")
VALID_VERDICTS = {"supported", "partial", "unsupported", "not_found", "unchecked"}


class CitationError(ValueError):
    """引用核验参数错误（中文可直接展示）。"""


def _now() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def extract_citations(text: str) -> list[dict[str, Any]]:
    """抽取 [1]、[2,3]、[1-3] 与 Author (2020) 两类引用，各保留出现上下文。"""
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for match in BRACKET_RE.finditer(text or ""):
        token = match.group(0)
        start = max(0, match.start() - 60)
        context = re.sub(r"\s+", " ", text[start : min(len(text), match.end() + 60)]).strip()
        key = ("bracket", match.start())
        if key not in seen:
            seen.add(key)
            found.append(
                {
                    "citation_text": token,
                    "identifier": f"num:{match.group(1)}",
                    "locator": f"char:{match.start()}",
                    "context": context,
                }
            )
    for match in AUTHOR_YEAR_RE.finditer(text or ""):
        token = match.group(0)
        start = max(0, match.start() - 60)
        context = re.sub(r"\s+", " ", text[start : min(len(text), match.end() + 60)]).strip()
        key = ("author", match.start())
        if key not in seen:
            seen.add(key)
            found.append(
                {
                    "citation_text": token,
                    "identifier": f"author_year:{match.group(1).strip()}:{match.group(2)}",
                    "locator": f"char:{match.start()}",
                    "context": context,
                }
            )
    found.sort(key=lambda item: int(item["locator"].split(":")[1]))
    return found


def _candidate_passages(
    conn: sqlite3.Connection, query: str, limit: int = 3
) -> list[dict[str, Any]]:
    words = [w for w in re.findall(r"[A-Za-z]{4,}|[\u4e00-\u9fff]{2,}", query)][:4]
    rows: list[sqlite3.Row] = []
    if words:
        clause = " OR ".join(["p.text LIKE ?"] * len(words))
        rows = conn.execute(
            "SELECT p.id, p.paper_id, p.section, p.page, p.text, pc.title AS paper_title"
            " FROM passage p JOIN paper pc ON pc.card_id = p.paper_id"
            f" WHERE {clause} LIMIT ?",
            (*[f"%{w}%" for w in words], limit),
        ).fetchall()
    if not rows:
        rows = conn.execute(
            "SELECT p.id, p.paper_id, p.section, p.page, p.text, pc.title AS paper_title"
            " FROM passage p JOIN paper pc ON pc.card_id = p.paper_id ORDER BY p.id LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "passage_id": int(row["id"]),
            "paper_id": int(row["paper_id"]),
            "paper_title": row["paper_title"] or "",
            "section": row["section"] or "",
            "page": row["page"],
            "text": (row["text"] or "")[:400],
        }
        for row in rows
    ]


def build_request(conn: sqlite3.Connection, manuscript_id: int) -> dict[str, Any]:
    manuscript = conn.execute(
        "SELECT * FROM manuscripts WHERE id=?", (int(manuscript_id),)
    ).fetchone()
    if manuscript is None:
        raise CitationError(f"稿件 {manuscript_id} 不存在")
    path = Path(str(manuscript["path"] or ""))
    if not path.is_file():
        raise CitationError("稿件文件不存在或不可读，无法抽取引用")
    text = path.read_text(encoding="utf-8", errors="replace")
    citations = extract_citations(text)
    conn.execute("DELETE FROM citation_checks WHERE manuscript_id=?", (int(manuscript_id),))
    items = []
    for citation in citations:
        candidates = _candidate_passages(conn, citation["context"])
        cur = conn.execute(
            "INSERT INTO citation_checks(manuscript_id, citation_text, identifier,"
            " query, status, verdict, evidence_json, checked_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                int(manuscript_id),
                citation["citation_text"],
                citation["identifier"],
                citation["context"][:300],
                "pending",
                "",
                json.dumps(
                    {"candidates": candidates, "locator": citation["locator"]}, ensure_ascii=False
                ),
                _now(),
            ),
        )
        items.append(
            {
                "citation_id": int(cur.lastrowid),
                "citation_text": citation["citation_text"],
                "identifier": citation["identifier"],
                "locator": citation["locator"],
                "context": citation["context"],
                "candidates": candidates,
            }
        )
    conn.commit()
    return {
        "schema": "provenio.citation_request/0.1",
        "manuscript_id": int(manuscript_id),
        "manuscript_title": manuscript["title"] or "",
        "note": (
            "核验结果由外部核验脚本通过 POST /api/library/citations/{manuscript_id}/results"
            " 写回；Studio 不调用模型。"
        ),
        "count": len(items),
        "items": items,
    }


def submit_results(
    conn: sqlite3.Connection, manuscript_id: int, results: list[dict[str, Any]]
) -> dict[str, Any]:
    now = _now()
    updated = 0
    for item in results or []:
        citation_id = item.get("citation_id")
        verdict = str(item.get("verdict") or "").strip()
        if citation_id is None:
            raise CitationError("每条结果必须包含 citation_id")
        if verdict not in VALID_VERDICTS:
            raise CitationError(f"verdict 只能是 {', '.join(sorted(VALID_VERDICTS))}")
        row = conn.execute(
            "SELECT evidence_json FROM citation_checks WHERE id=? AND manuscript_id=?",
            (int(citation_id), int(manuscript_id)),
        ).fetchone()
        if row is None:
            raise CitationError(f"引用核验记录 {citation_id} 不存在或不属于该稿件")
        try:
            evidence = json.loads(row["evidence_json"] or "{}")
        except json.JSONDecodeError:
            evidence = {}
        evidence["verification"] = {
            "verdict": verdict,
            "note": str(item.get("note") or "")[:1000],
            "evidence_passage_ids": item.get("evidence_passage_ids") or [],
            "checker": str(item.get("checker") or "external")[:80],
        }
        conn.execute(
            "UPDATE citation_checks SET status='checked', verdict=?, evidence_json=?,"
            " checked_at=? WHERE id=?",
            (verdict, json.dumps(evidence, ensure_ascii=False), now, int(citation_id)),
        )
        updated += 1
    conn.commit()
    return {"manuscript_id": int(manuscript_id), "updated": updated, "checked_at": now}


def list_checks(conn: sqlite3.Connection, manuscript_id: int | None = None) -> dict[str, Any]:
    args: list[Any] = []
    where = ""
    if manuscript_id is not None:
        where = " WHERE manuscript_id=?"
        args.append(int(manuscript_id))
    rows = conn.execute(f"SELECT * FROM citation_checks{where} ORDER BY id", args).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        try:
            item["evidence"] = json.loads(item.pop("evidence_json") or "{}")
        except json.JSONDecodeError:
            item["evidence"] = {}
        items.append(item)
    counts: dict[str, int] = {}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {"count": len(items), "counts": counts, "items": items}
