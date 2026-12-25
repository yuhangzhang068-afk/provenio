"""引用逐条核验 REST 接口（S5 Track C）。"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from provenio.api import citation_ops


class CitationResultItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    citation_id: int
    verdict: str
    note: str = ""
    evidence_passage_ids: list[int] = Field(default_factory=list)
    checker: str = "external"


class CitationResultsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    results: list[CitationResultItem]


def register_citation_routes(app: FastAPI, *, db) -> None:
    @app.post("/api/library/citations/{manuscript_id}/request", tags=["引用核验"])
    def api_citation_request(manuscript_id: int) -> dict[str, Any]:
        conn = db()
        try:
            return citation_ops.build_request(conn, manuscript_id)
        except citation_ops.CitationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/library/citations/{manuscript_id}/results", tags=["引用核验"])
    def api_citation_results(manuscript_id: int, payload: CitationResultsRequest) -> dict[str, Any]:
        conn = db()
        try:
            return citation_ops.submit_results(
                conn, manuscript_id, [item.model_dump() for item in payload.results]
            )
        except citation_ops.CitationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/library/citations", tags=["引用核验"])
    def api_citation_list(manuscript_id: int | None = Query(None)) -> dict[str, Any]:
        conn = db()
        try:
            return citation_ops.list_checks(conn, manuscript_id=manuscript_id)
        finally:
            conn.close()
