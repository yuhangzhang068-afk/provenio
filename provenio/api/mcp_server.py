"""Provenio MCP 服务（stdio）：6 个只读工具 + 2 个只写档案库的登记入口。

只写档案库（registry.db），不写、不改、不删任何被扫描文件。默认数据库路径可由
环境变量 PROVENIO_DB 或命令行 --db 指定。
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from provenio.registry.migrations import init_db
from provenio.registry.queries import add_link
from provenio.registry.queries import get_card as query_card
from provenio.registry.queries import list_recent as query_recent
from provenio.registry.queries import provenance as query_provenance
from provenio.registry.queries import status_of as query_status
from provenio.registry.repository import now_iso, upsert_card
from provenio.registry.search import search as search_cards

VALID_RELS = ("derived_from", "uses", "cites", "supersedes", "binds_to", "verified_by")


def _project_id(conn: sqlite3.Connection, project: str | None) -> int | None:
    if project is None:
        return None
    row = conn.execute("SELECT id FROM projects WHERE name=?", (project,)).fetchone()
    if row is None:
        raise ValueError(f"项目不存在: {project}")
    return int(row["id"])


def _open(db_path: Path):
    if db_path.parent and str(db_path.parent) not in ("", "."):
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return init_db(db_path)


def _find_result(conn: sqlite3.Connection, question: str, limit: int = 5) -> list[dict]:
    candidates = search_cards(conn, question, limit=max(limit * 5, 20))
    if not candidates:
        return []
    status_priority = {"final": 0, "draft": 1, "unclaimed": 2}
    candidates.sort(
        key=lambda r: (
            status_priority.get(r["status"], 3),
            -r["score"],
            -int(r["card_id"]),
        )
    )
    results: list[dict] = []
    for item in candidates[:limit]:
        prov = query_provenance(conn, item["card_id"]) or {}
        card = prov.get("card", {})
        results.append(
            {
                "card_id": item["card_id"],
                "title": item["title"],
                "status": item["status"],
                "kind": item["kind"],
                "source_path": item["source_path"],
                "summary": item["summary"],
                "question": card.get("question", ""),
                "provenance": {
                    "links": prov.get("links", []),
                    "assets": prov.get("assets", []),
                    "ledger_refs": prov.get("ledger_refs", []),
                    "numbers": prov.get("numbers", []),
                },
            }
        )
    return results


def create_server(db_path: str | Path | None = None) -> MCPServer:
    db = Path(db_path or os.environ.get("PROVENIO_DB", "registry.db"))
    server = MCPServer(
        "provenio",
        instructions=(
            "Provenio 科研档案库：查询卡片、来源与最近变动；"
            "登记工具只写档案库，不会改动用户的任何文件。"
        ),
    )

    @server.tool()
    def search(
        query: str,
        kind: str | None = None,
        status: str | None = None,
        limit: int = 20,
    ) -> list[dict]:
        """全文检索卡片（1–2 字自动走二元切分表），返回卡片与文件路径。"""
        conn = _open(db)
        try:
            return search_cards(conn, query, kind=kind, status=status, limit=limit)
        finally:
            conn.close()

    @server.tool()
    def find_result(question: str, limit: int = 5) -> list[dict]:
        """按问题查找最相关的结论卡及其溯源链（优先终稿，其次草稿/未认领）。"""
        conn = _open(db)
        try:
            return _find_result(conn, question, limit=limit)
        finally:
            conn.close()

    @server.tool()
    def get_card(card_id: int) -> dict:
        """返回卡片详情，包括摘要中每个数字的来源指针与核验状态。"""
        conn = _open(db)
        try:
            card = query_card(conn, card_id)
            if card is None:
                return {"error": f"卡片不存在: {card_id}"}
            return card
        finally:
            conn.close()

    @server.tool()
    def provenance(card_id: int) -> dict:
        """返回卡片的上游关联、资产、账本事件与数字来源。"""
        conn = _open(db)
        try:
            prov = query_provenance(conn, card_id)
            if prov is None:
                return {"error": f"卡片不存在: {card_id}"}
            return prov
        finally:
            conn.close()

    @server.tool()
    def list_recent(
        project: str | None = None,
        days: int = 7,
        limit: int = 20,
    ) -> list[dict]:
        """列出最近变动的卡片（按 updated_at 降序）。"""
        conn = _open(db)
        try:
            pid = _project_id(conn, project)
            return query_recent(conn, project_id=pid, days=days, limit=limit)
        finally:
            conn.close()

    @server.tool()
    def status_of(project: str | None = None) -> dict:
        """项目健康：草稿/终稿/未认领数量、离线卷、孤儿资产、未核验数字。"""
        conn = _open(db)
        try:
            pid = _project_id(conn, project)
            return query_status(conn, pid)
        finally:
            conn.close()

    @server.tool()
    def register_card(
        project: str,
        title: str,
        kind: str = "result",
        summary: str = "",
        question: str = "",
        status: str = "unclaimed",
        source_ref: str | None = None,
        source_path: str | None = None,
        thesis_ref: str | None = None,
        sources: dict[str, dict] | None = None,
    ) -> dict:
        """登记一张卡片（只写档案库，created_by=agent、confirmed_by_user=0）。

        sources: {数字文本: 来源指针}，例如 {"0.05": {"path": "result.csv", "locator": "row 3"}}；
        缺失或无效指针的数字自动标为未核验。
        """
        conn = _open(db)
        try:
            pid = _project_id(conn, project)
            card_id = upsert_card(
                conn,
                int(pid),
                kind=kind,
                title=title,
                summary=summary,
                body="",
                question=question,
                status=status,
                thesis_ref=thesis_ref,
                created_by="agent",
                source_ref=source_ref or f"mcp:{now_iso()}:{title}",
                source_path=source_path,
                confirmed_by_user=0,
                extra={"registered_via": "mcp"},
                number_sources=sources,
            )
            card = query_card(conn, card_id)
            return {"card_id": card_id, "registered": True, "card": card}
        finally:
            conn.close()

    @server.tool()
    def link(
        src_type: str,
        src_id: str,
        dst_type: str,
        dst_id: str,
        rel: str,
    ) -> dict:
        """建立关联（rel: derived_from/uses/cites/supersedes/binds_to/verified_by）。"""
        if rel not in VALID_RELS:
            raise ValueError(f"非法关系: {rel}")
        conn = _open(db)
        try:
            existing = conn.execute(
                "SELECT id FROM links WHERE src_type=? AND src_id=? AND dst_type=? "
                "AND dst_id=? AND rel=?",
                (src_type, str(src_id), dst_type, str(dst_id), rel),
            ).fetchone()
            if existing is not None:
                return {"link_id": int(existing["id"]), "linked": True, "duplicate": True}
            link_id = add_link(conn, src_type, src_id, dst_type, dst_id, rel)
            return {"link_id": link_id, "linked": True, "duplicate": False}
        finally:
            conn.close()

    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provenio MCP 服务（stdio）")
    parser.add_argument(
        "--db",
        default=os.environ.get("PROVENIO_DB", "registry.db"),
        help="档案库路径（默认取 PROVENIO_DB 或 registry.db）",
    )
    args = parser.parse_args(argv)
    create_server(args.db).run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
