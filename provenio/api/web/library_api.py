"""文献库只读浏览与本地 PDF 登记接口（W7，底座接入）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from provenio.adapters import pdf as pdf_adapter
from provenio.registry import library, library_text
from provenio.registry.scanner import ensure_project


class LibrarySummary(BaseModel):
    papers: int = 0
    passages: int = 0
    claims: int = 0
    unchecked_claims: int = 0
    reading_list: int = 0
    notice_flagged: int = 0


class LibraryPaper(BaseModel):
    card_id: int
    title: str
    doi: str | None = None
    year: int | None = None
    venue: str = ""
    corpus: str = "public"
    notice_status: str = "unchecked"
    notice_checked_at: str | None = None


class LibraryPaperList(BaseModel):
    count: int
    items: list[LibraryPaper]


class LibraryPassage(BaseModel):
    passage_id: int | None = None
    paper_id: int
    paper_title: str = ""
    section: str = ""
    page: int | None = None
    text: str = ""
    snippet: str = ""
    score: float | None = None


class LibraryPassageList(BaseModel):
    count: int
    items: list[LibraryPassage]


class LibraryReadingItem(BaseModel):
    card_id: int | None = None
    paper_id: int | None = None
    title: str = ""
    corpus: str = ""
    status: str = ""
    meta: dict[str, Any] = {}


class LibraryReadingList(BaseModel):
    count: int
    items: list[dict[str, Any]]


class LibraryImportRequest(BaseModel):
    path: str
    title: str | None = None
    corpus: str = "public"


def register_library_routes(app: FastAPI, *, db) -> None:
    @app.get("/api/library/summary", response_model=LibrarySummary, tags=["文献"])
    def api_library_summary() -> dict[str, Any]:
        conn = db()
        try:
            papers = int(conn.execute("SELECT COUNT(*) AS n FROM paper").fetchone()["n"])
            passages = int(conn.execute("SELECT COUNT(*) AS n FROM passage").fetchone()["n"])
            claims = int(conn.execute("SELECT COUNT(*) AS n FROM claim").fetchone()["n"])
            unchecked = int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM claim WHERE status = 'unchecked'"
                ).fetchone()["n"]
            )
            flagged = int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM paper WHERE notice_status IN"
                    " ('retracted', 'corrected', 'concern')"
                ).fetchone()["n"]
            )
            reading = len(library_text.reading_list_rows(conn))
            return {
                "papers": papers,
                "passages": passages,
                "claims": claims,
                "unchecked_claims": unchecked,
                "reading_list": reading,
                "notice_flagged": flagged,
            }
        finally:
            conn.close()

    @app.get("/api/library/papers", response_model=LibraryPaperList, tags=["文献"])
    def api_library_papers(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
        conn = db()
        try:
            rows = conn.execute(
                "SELECT card_id, title, doi, year, venue, corpus, notice_status,"
                " notice_checked_at FROM v_library_papers ORDER BY card_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            items = [dict(row) for row in rows]
            return {"count": len(items), "items": items}
        except Exception as exc:  # 文献表不存在时返回空列表而不是 500
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/library/passages", response_model=LibraryPassageList, tags=["文献"])
    def api_library_passages(
        query: str = "", limit: int = Query(20, ge=1, le=100)
    ) -> dict[str, Any]:
        conn = db()
        try:
            if query.strip():
                hits = library_text.search_passages(conn, query, limit=limit)
                items = []
                for hit in hits:
                    items.append(
                        {
                            "passage_id": hit.get("passage_id") or hit.get("id"),
                            "paper_id": hit.get("paper_id"),
                            "paper_title": hit.get("paper_title") or hit.get("title") or "",
                            "section": hit.get("section") or "",
                            "page": hit.get("page"),
                            "text": hit.get("text") or "",
                            "snippet": hit.get("snippet") or "",
                            "score": hit.get("score"),
                        }
                    )
                return {"count": len(items), "items": items}
            rows = conn.execute(
                "SELECT p.id AS passage_id, p.paper_id, c.title AS paper_title, p.section,"
                " p.page, p.text FROM passage p JOIN cards c ON c.id = p.paper_id"
                " ORDER BY p.id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            items = [
                {
                    "passage_id": int(row["passage_id"]),
                    "paper_id": int(row["paper_id"]),
                    "paper_title": row["paper_title"] or "",
                    "section": row["section"] or "",
                    "page": row["page"],
                    "text": row["text"] or "",
                    "snippet": (row["text"] or "")[:120],
                    "score": None,
                }
                for row in rows
            ]
            return {"count": len(items), "items": items}
        finally:
            conn.close()

    @app.get("/api/library/reading-list", response_model=LibraryReadingList, tags=["文献"])
    def api_library_reading_list() -> dict[str, Any]:
        conn = db()
        try:
            rows = library_text.reading_list_rows(conn, limit=200)
            return {"count": len(rows), "items": [dict(row) for row in rows]}
        finally:
            conn.close()

    @app.post("/api/library/import", response_model=LibraryPaper, tags=["文献"])
    def api_library_import(payload: LibraryImportRequest) -> dict[str, Any]:
        source = Path(payload.path).expanduser()
        if not source.is_file():
            raise HTTPException(status_code=400, detail=f"文件不存在：{payload.path}")
        if payload.corpus not in {"public", "private"}:
            raise HTTPException(status_code=400, detail="corpus 只能是 public 或 private")
        conn = db()
        try:
            extraction = pdf_adapter.extract_pdf(source, max_pages=200)
            first_page = extraction.pages[0] if extraction.pages else ""
            project_id = ensure_project(conn, "Provenio", None)
            registration = library.register_pdf(
                conn,
                project_id=project_id,
                pdf_path=str(source),
                corpus=payload.corpus,
                created_by="studio",
                first_page_text=first_page,
                title_hint=(payload.title or "").strip() or None,
            )
            drafts = library_text.chunk_pages(extraction.pages)
            library_text.store_passages(conn, paper_id=registration.card_id, passages=drafts)
            row = conn.execute(
                "SELECT card_id, title, doi, year, venue, corpus, notice_status,"
                " notice_checked_at FROM v_library_papers WHERE card_id = ?",
                (registration.card_id,),
            ).fetchone()
            return dict(row)
        except HTTPException:
            raise
        except Exception as exc:  # PDF 解析失败 / 登记失败给出可读原因
            raise HTTPException(status_code=400, detail=f"导入失败：{exc}") from exc
        finally:
            conn.close()
