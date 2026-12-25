# ruff: noqa: E501
"""知识库与本地问答 API（V2.1）：条目/标签/双向链接、台账文本导入、检索问答与引用核查。"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict


class KnowledgeCreateRequest(BaseModel):
    kind: str = "note"
    title: str
    body: str
    tags: str = ""
    source_path: str = ""
    location: str = ""
    links: list[dict[str, Any]] = []


class KnowledgeUpdateRequest(BaseModel):
    kind: str | None = None
    title: str | None = None
    body: str | None = None
    tags: str | None = None


class KnowledgeLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_type: str
    target_id: int
    note: str = ""


class QAAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str
    mode: str = "retrieve"
    k: int = 5


class ZoteroImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = ""
    content: str = ""
    format: str = "auto"


class ChannelToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disabled: bool


def register_knowledge_routes(app: FastAPI, *, db, data_dir: str) -> None:
    from provenio.api import ai_channels, knowledge_ops, profile_ops, qa_ops

    @app.get("/api/knowledge/stats", tags=["知识库"])
    def api_knowledge_stats() -> dict[str, Any]:
        conn = db()
        try:
            return knowledge_ops.stats(conn)
        finally:
            conn.close()

    @app.get("/api/knowledge", tags=["知识库"])
    def api_knowledge_list(
        q: str = Query(""),
        kind: str = Query(""),
        tag: str = Query(""),
        target_type: str = Query(""),
        target_id: int | None = Query(None),
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        conn = db()
        try:
            return knowledge_ops.list_entries(
                conn, q=q, kind=kind, tag=tag, target_type=target_type, target_id=target_id, limit=limit
            )
        finally:
            conn.close()

    @app.post("/api/knowledge", tags=["知识库"])
    def api_knowledge_create(payload: KnowledgeCreateRequest) -> dict[str, Any]:
        conn = db()
        try:
            return knowledge_ops.create_entry(
                conn,
                kind=payload.kind,
                title=payload.title,
                body=payload.body,
                tags=payload.tags,
                source_path=payload.source_path,
                location=payload.location,
                links=payload.links,
            )
        finally:
            conn.close()

    @app.post("/api/knowledge/import-hub", tags=["知识库"])
    def api_knowledge_import() -> dict[str, Any]:
        conn = db()
        try:
            return knowledge_ops.import_hub_notes(conn)
        finally:
            conn.close()

    @app.post("/api/knowledge/reindex", tags=["知识库"])
    def api_knowledge_reindex() -> dict[str, Any]:
        conn = db()
        try:
            return knowledge_ops.reindex_embeddings(conn)
        finally:
            conn.close()

    @app.post("/api/knowledge/import-zotero", tags=["知识库"])
    def api_knowledge_import_zotero(payload: ZoteroImportRequest) -> dict[str, Any]:
        conn = db()
        try:
            return knowledge_ops.import_zotero(
                conn, path=payload.path, content=payload.content, fmt=payload.format
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Zotero 导入失败：{type(exc).__name__}: {str(exc)[:160]}") from exc
        finally:
            conn.close()

    @app.get("/api/knowledge/{entry_id}", tags=["知识库"])
    def api_knowledge_get(entry_id: int) -> dict[str, Any]:
        conn = db()
        try:
            item = knowledge_ops.get_entry(conn, entry_id)
        finally:
            conn.close()
        if item is None:
            raise HTTPException(status_code=404, detail=f"知识条目 #{entry_id} 不存在")
        return item

    @app.patch("/api/knowledge/{entry_id}", tags=["知识库"])
    def api_knowledge_update(entry_id: int, payload: KnowledgeUpdateRequest) -> dict[str, Any]:
        conn = db()
        try:
            fields = {k: v for k, v in payload.model_dump().items() if v is not None}
            item = knowledge_ops.update_entry(conn, entry_id, fields)
        finally:
            conn.close()
        if item is None:
            raise HTTPException(status_code=404, detail=f"知识条目 #{entry_id} 不存在")
        return item

    @app.delete("/api/knowledge/{entry_id}", tags=["知识库"])
    def api_knowledge_delete(entry_id: int) -> dict[str, Any]:
        conn = db()
        try:
            ok = knowledge_ops.delete_entry(conn, entry_id)
        finally:
            conn.close()
        if not ok:
            raise HTTPException(status_code=404, detail=f"知识条目 #{entry_id} 不存在")
        return {"ok": True, "id": entry_id}

    @app.post("/api/knowledge/{entry_id}/links", tags=["知识库"])
    def api_knowledge_link(entry_id: int, payload: KnowledgeLinkRequest) -> dict[str, Any]:
        conn = db()
        try:
            ok = knowledge_ops.add_link(
                conn, entry_id, target_type=payload.target_type, target_id=payload.target_id, note=payload.note
            )
        finally:
            conn.close()
        if not ok:
            raise HTTPException(status_code=404, detail=f"知识条目 #{entry_id} 不存在")
        return {"ok": True, "entry_id": entry_id}

    @app.get("/api/qa/modes", tags=["本地问答"])
    def api_qa_modes() -> dict[str, Any]:
        conn = db()
        try:
            return {"default": "retrieve", "modes": ai_channels.channel_modes(conn)}
        finally:
            conn.close()

    @app.post("/api/qa/ask", tags=["本地问答"])
    def api_qa_ask(payload: QAAskRequest) -> dict[str, Any]:
        conn = db()
        try:
            values = profile_ops.resolve(data_dir)["values"]
            return qa_ops.ask(
                conn, payload.question, mode=payload.mode, k=payload.k, values=values
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post("/api/ai/channels/{channel}/toggle", tags=["本地问答"])
    def api_ai_toggle(channel: str, payload: ChannelToggleRequest) -> dict[str, Any]:
        conn = db()
        try:
            return ai_channels.set_channel_disabled(conn, channel, payload.disabled)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/qa/logs", tags=["本地问答"])
    def api_qa_logs(limit: int = Query(30, ge=1, le=200)) -> dict[str, Any]:
        conn = db()
        try:
            rows = conn.execute(
                "SELECT id, question, mode, answer, citations_json, refused, duration_ms, "
                "created_at, profile_hash FROM qa_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            items = []
            for row in rows:
                item = dict(row)
                item["citations"] = __import__("json").loads(item.pop("citations_json") or "[]")
                items.append(item)
            return {"count": len(items), "items": items}
        finally:
            conn.close()
