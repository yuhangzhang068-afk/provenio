"""Provenio 本地网页的 REST 应用（波次 B · B3）。

接口按 `docs/ARCHITECTURE.md` 的 5 个核心任务组织。所有指标来自真实档案库；
没有任何占位数字。运行方式：

    studio web --db <档案库.db> --port 8765
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from provenio.adapters.crosscheck import CrosscheckError
from provenio.api import numbers_ops, review_ops
from provenio.api.web import records
from provenio.api.web.analysis_api import register_analysis_routes
from provenio.api.web.citation_api import register_citation_routes
from provenio.api.web.consistency_api import register_consistency_routes
from provenio.api.web.datasets_api import register_dataset_routes
from provenio.api.web.decision_agent_api import register_agent_routes, register_decision_routes
from provenio.api.web.environments_api import register_environment_routes
from provenio.api.web.execution_api import register_execution_routes
from provenio.api.web.files_api import register_file_routes
from provenio.api.web.gate_api import register_gate_routes
from provenio.api.web.home_api import register_home_routes
from provenio.api.web.knowledge_api import register_knowledge_routes
from provenio.api.web.library_api import register_library_routes
from provenio.api.web.metrics import job_metrics
from provenio.api.web.modalities_api import register_modality_routes
from provenio.api.web.registry_api import register_registry_routes
from provenio.api.web.reports_api import register_report_routes
from provenio.api.web.researchhub_api import register_researchhub_routes
from provenio.api.web.s6_api import register_s6_routes
from provenio.api.web.scan_stream import MANAGER
from provenio.api.web.schemas import (
    BindRequest,
    BindResponse,
    CardDetail,
    ClaimRow,
    ConfirmClaimRequest,
    CrosscheckResponse,
    FamilyActionResponse,
    FamilyListResponse,
    Health,
    JobsResponse,
    ManuscriptDetail,
    ManuscriptListResponse,
    NumberRow,
    OrphanResponse,
    PendingResponse,
    ProvenanceResponse,
    RegisterManuscriptRequest,
    ReviewReport,
    ScanEvent,
    SearchResponse,
    StalenessResult,
    StaleResponse,
)
from provenio.api.web.seal_api import register_seal_routes
from provenio.registry import numbers as numbers_repo
from provenio.registry.families import confirm_proposal, list_proposals, reject_proposal
from provenio.registry.migrations import connect, migrate
from provenio.registry.search import search

DEFAULT_DB = "registry.db"
DEFAULT_SCAN_CONFIG = ".cache/scan_roots.yaml"
DEFAULT_CROSSCHECK_WORK = ".cache/crosscheck"
DEFAULT_DATA_DIR = ".local_data"


def _card_detail(conn, card_id: int) -> dict[str, Any]:
    card = records.card_detail(conn, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail=f"卡片 {card_id} 不存在")
    return card


def create_app(
    db_path: str | Path | None = None,
    scan_config: str | Path | None = None,
    crosscheck_root: str | Path | None = None,
    work_dir: str | Path | None = None,
    data_dir: str | Path | None = None,
) -> FastAPI:
    """创建 FastAPI 应用；档案库路径默认取环境变量 PROVENIO_DB。"""
    resolved_db = str(db_path or os.environ.get("PROVENIO_DB", DEFAULT_DB))
    resolved_config = str(
        scan_config or os.environ.get("PROVENIO_SCAN_CONFIG", DEFAULT_SCAN_CONFIG)
    )
    resolved_crosscheck = crosscheck_root or os.environ.get("PROVENIO_CROSSCHECK_ROOT") or None
    resolved_work = str(work_dir or os.environ.get("PROVENIO_WORK_DIR", DEFAULT_CROSSCHECK_WORK))
    resolved_data = str(data_dir or os.environ.get("PROVENIO_DATA_DIR", DEFAULT_DATA_DIR))

    app = FastAPI(
        title="Provenio 本地接口",
        version="0.2.0",
        description="本地优先科研工作台的只读查询与人工确认接口；指标全部来自真实档案库。",
    )
    app.state.db_path = resolved_db
    app.state.scan_config = resolved_config
    app.state.crosscheck_root = resolved_crosscheck
    app.state.work_dir = resolved_work
    app.state.data_dir = resolved_data

    @app.exception_handler(sqlite3.Error)
    async def _sqlite_error(_request, exc: sqlite3.Error) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": f"档案库不可用或只读：{exc}"})

    @app.exception_handler(PermissionError)
    async def _permission_error(_request, exc: PermissionError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": f"路径不可写：{exc}"})

    # 旧档案库打开时自动升级到最新迁移（例如补上 PF1 的稿件数字表）。
    def db():
        conn = connect(resolved_db)
        try:
            migrate(conn)
        except Exception:
            conn.close()
            raise
        return conn

    @app.get("/api/health", response_model=Health, tags=["基础"])
    def health() -> Health:
        conn = db()
        try:
            total = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        finally:
            conn.close()
        return Health(
            ok=True,
            db=Path(resolved_db).name,
            cards_total=int(total),
            data_dir=resolved_data,
            crosscheck_configured=bool(resolved_crosscheck),
        )

    @app.get("/api/jobs", response_model=JobsResponse, tags=["任务"])
    def jobs() -> JobsResponse:
        conn = db()
        try:
            raw = job_metrics(conn)
        finally:
            conn.close()
        labels = {
            "total": "卡片总数",
            "confirmed_by_user": "已人工确认",
            "with_source_path": "带来源路径",
            "existing": "现存资产",
            "scripts": "脚本",
            "tables": "表",
            "with_sha256": "已有哈希",
        }
        card_metrics = [
            {
                "key": "total",
                "label": labels["total"],
                "value": raw["cards"]["total"],
                "unit": "张",
                "basis": "cards 表计数",
            },
            {
                "key": "confirmed_by_user",
                "label": labels["confirmed_by_user"],
                "value": raw["cards"]["confirmed_by_user"],
                "unit": "张",
                "basis": "cards.confirmed_by_user=1 的计数",
            },
            {
                "key": "with_source_path",
                "label": labels["with_source_path"],
                "value": raw["cards"]["with_source_path"],
                "unit": "张",
                "basis": "cards.source_path 非空的计数",
            },
        ]
        asset_metrics = [
            {
                "key": "existing",
                "label": labels["existing"],
                "value": raw["assets"]["existing"],
                "unit": "个",
                "basis": "assets.exists_flag=1 的计数",
            },
            {
                "key": "scripts",
                "label": labels["scripts"],
                "value": raw["assets"]["scripts"],
                "unit": "个",
                "basis": "assets.kind='script' 的计数",
            },
            {
                "key": "tables",
                "label": labels["tables"],
                "value": raw["assets"]["tables"],
                "unit": "个",
                "basis": "assets.kind='table' 的计数",
            },
            {
                "key": "with_sha256",
                "label": labels["with_sha256"],
                "value": raw["assets"]["with_sha256"],
                "unit": "个",
                "basis": "assets.sha256 非空的计数",
            },
        ]
        job_cards = []
        for job in raw["jobs"]:
            metrics = []
            for key, value in job["metrics"].items():
                metrics.append(
                    {
                        "key": key,
                        "label": key,
                        "value": value,
                        "unit": None,
                        "basis": job["basis"],
                    }
                )
            job_cards.append(
                {
                    "id": job["id"],
                    "name": job["name"],
                    "summary": job["summary"],
                    "metrics": metrics,
                    "basis": job["basis"],
                }
            )
        return JobsResponse(
            cards=raw["cards"],
            assets=raw["assets"],
            tiles=[*card_metrics, *asset_metrics],
            jobs=job_cards,
        )

    @app.get("/api/search", response_model=SearchResponse, tags=["检索"])
    def api_search(
        q: str = Query(..., description="查询词"),
        limit: int = Query(20, ge=1, le=100),
        kind: str | None = None,
        status: str | None = None,
    ) -> SearchResponse:
        conn = db()
        try:
            rows = search(conn, q, limit=limit, kind=kind, status=status)
        finally:
            conn.close()
        results = []
        for row in rows:
            results.append(
                {
                    "result_type": row.get("result_type", "card"),
                    "card_id": row.get("card_id"),
                    "asset_id": row.get("asset_id"),
                    "title": row.get("title") or "",
                    "summary": row.get("summary") or "",
                    "snippet": row.get("snippet") or "",
                    "kind": row.get("kind"),
                    "status": row.get("status"),
                    "path": row.get("path"),
                    "rel_path": row.get("rel_path"),
                    "score": float(row.get("score") or 0),
                    "updated_at": row.get("updated_at"),
                    "matched_table": row.get("matched_table"),
                }
            )
        return SearchResponse(query=q, count=len(results), results=results)

    @app.get("/api/cards", tags=["卡片"])
    def api_cards(limit: int = Query(50, ge=1, le=200)) -> list[dict[str, Any]]:
        """卡片列表（按 id 倒序），供项目总览使用。"""
        conn = db()
        try:
            rows = conn.execute(
                "SELECT id, title, kind, status, updated_at, source_path FROM cards "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "card_id": int(row["id"]),
                "title": row["title"],
                "kind": row["kind"],
                "status": row["status"],
                "updated_at": row["updated_at"],
                "source_path": row["source_path"],
            }
            for row in rows
        ]

    @app.get("/api/cards/{card_id}", response_model=CardDetail, tags=["卡片"])
    def api_card(card_id: int) -> dict[str, Any]:
        conn = db()
        try:
            return _card_detail(conn, card_id)
        finally:
            conn.close()

    @app.get("/api/families", response_model=FamilyListResponse, tags=["版本裁决"])
    def api_families(state: str | None = "proposed") -> FamilyListResponse:
        conn = db()
        try:
            items = list_proposals(conn, state=state) if state else records.families(conn)
        finally:
            conn.close()
        proposals = []
        for item in items:
            proposals.append(
                {
                    "id": int(item["id"]),
                    "name": item["name"],
                    "rule": item["rule"],
                    "members": list(item.get("members") or []),
                    "successor": item.get("successor"),
                    "state": item["state"],
                    "created_at": item.get("created_at"),
                }
            )
        return FamilyListResponse(count=len(proposals), proposals=proposals)

    @app.post(
        "/api/families/{proposal_id}/confirm",
        response_model=FamilyActionResponse,
        tags=["版本裁决"],
    )
    def api_confirm_family(proposal_id: int) -> FamilyActionResponse:
        conn = db()
        try:
            affected = confirm_proposal(conn, proposal_id)
        finally:
            conn.close()
        return FamilyActionResponse(
            ok=True, proposal_id=proposal_id, state="confirmed", affected_assets=int(affected)
        )

    @app.post(
        "/api/families/{proposal_id}/reject",
        response_model=FamilyActionResponse,
        tags=["版本裁决"],
    )
    def api_reject_family(proposal_id: int) -> FamilyActionResponse:
        conn = db()
        try:
            reject_proposal(conn, proposal_id)
        finally:
            conn.close()
        return FamilyActionResponse(ok=True, proposal_id=proposal_id, state="rejected")

    @app.get("/api/numbers", response_model=list[NumberRow], tags=["数字溯源"])
    def api_numbers(limit: int = Query(100, ge=1, le=500)) -> list[dict[str, Any]]:
        conn = db()
        try:
            rows = records.card_numbers(conn, limit=limit)
        finally:
            conn.close()
        return rows

    @app.post("/api/numbers/{number_id}/bind", response_model=BindResponse, tags=["数字溯源"])
    def api_bind_number(number_id: int, payload: BindRequest) -> BindResponse:
        conn = db()
        try:
            ok = records.bind_number(
                conn, number_id=number_id, pointer=payload.pointer, verified=payload.verified
            )
        finally:
            conn.close()
        if not ok:
            raise HTTPException(status_code=404, detail=f"数字 {number_id} 不存在")
        return BindResponse(ok=True, number_id=number_id, verified=1 if payload.verified else 0)

    @app.get("/api/orphans", response_model=OrphanResponse, tags=["孤儿与过期"])
    def api_orphans(limit: int = Query(50, ge=1, le=500), kind: str | None = None):
        conn = db()
        try:
            return records.orphan_assets(conn, limit=limit, kind=kind)
        finally:
            conn.close()

    @app.get("/api/stale", response_model=StaleResponse, tags=["孤儿与过期"])
    def api_stale(limit: int = Query(50, ge=1, le=500)):
        conn = db()
        try:
            return records.stale_candidates(conn, limit=limit)
        finally:
            conn.close()

    @app.post("/api/binding/preview", tags=["数字溯源"])
    def api_binding_preview(payload: dict[str, Any]) -> dict[str, Any]:
        """稿件数字绑定预览：只读，不写任何文件。"""
        from provenio.adapters.binding import bind_report

        manuscript = str(payload.get("manuscript") or "")
        tables_dir = str(payload.get("tables_dir") or "")
        if not manuscript.strip():
            raise HTTPException(status_code=400, detail="缺少稿件正文")
        if not tables_dir:
            raise HTTPException(status_code=400, detail="缺少结果表目录")
        root = Path(tables_dir).expanduser()
        if not root.is_dir():
            raise HTTPException(status_code=400, detail=f"结果表目录不存在：{tables_dir}")
        return bind_report(manuscript, root)

    @app.get("/api/delivery", tags=["交付包"])
    def api_delivery(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
        conn = db()
        try:
            return records.delivery_manifest(conn, limit=limit)
        finally:
            conn.close()

    @app.get("/api/consistency", tags=["一致性监视"])
    def api_consistency(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        conn = db()
        try:
            return records.consistency_summary(conn, limit=limit)
        finally:
            conn.close()

    @app.get("/api/provenance/{card_id}", response_model=ProvenanceResponse, tags=["溯源"])
    def api_provenance(card_id: int) -> ProvenanceResponse:
        conn = db()
        try:
            graph = records.provenance_graph(conn, card_id)
        finally:
            conn.close()
        if graph is None:
            raise HTTPException(status_code=404, detail=f"卡片 {card_id} 不存在")
        return ProvenanceResponse(**graph)

    @app.get("/api/scan/events", tags=["扫描"])
    def api_scan_events() -> StreamingResponse:
        """增量扫描的流式过程反馈（SSE）。"""
        subscriber = MANAGER.subscribe()

        def stream() -> Iterator[str]:
            try:
                yield "event: ping\ndata: {}\n\n"
                while True:
                    try:
                        event = subscriber.get(timeout=15)
                    except Exception:
                        yield "event: ping\ndata: {}\n\n"
                        continue
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    if event.get("done"):
                        break
            finally:
                MANAGER.unsubscribe(subscriber)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/api/scan/incremental", response_model=ScanEvent, tags=["扫描"])
    def api_scan_incremental(force_cold: bool = Query(False)) -> ScanEvent:
        started = MANAGER.start(resolved_db, resolved_config, force_cold=force_cold)
        if not started:
            raise HTTPException(status_code=409, detail="已有扫描在进行中")
        return ScanEvent(
            step="start",
            title="开始增量扫描",
            detail="进度会通过 /api/scan/events 推送",
            done=False,
        )

    # ---- PF1：数字溯源（稿件数值主张 → 候选来源 → 人工确认 → 过期 → crosscheck） ----

    @app.post("/api/manuscripts", response_model=ManuscriptDetail, tags=["数字溯源"])
    def api_register_manuscript(payload: RegisterManuscriptRequest) -> dict[str, Any]:
        conn = db()
        try:
            return numbers_ops.register_manuscript(
                conn, payload.path, payload.tables_dir, payload.title
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # 读取 docx / xlsx 失败时给出可读原因
            raise HTTPException(status_code=400, detail=f"抽取失败：{exc}") from exc
        finally:
            conn.close()

    @app.get("/api/manuscripts", response_model=ManuscriptListResponse, tags=["数字溯源"])
    def api_list_manuscripts() -> ManuscriptListResponse:
        conn = db()
        try:
            items = numbers_repo.list_manuscripts(conn)
        finally:
            conn.close()
        return ManuscriptListResponse(count=len(items), items=items)

    @app.get("/api/manuscripts/{manuscript_id}", response_model=ManuscriptDetail, tags=["数字溯源"])
    def api_manuscript(manuscript_id: int) -> dict[str, Any]:
        conn = db()
        try:
            numbers_repo.refresh_staleness(conn, manuscript_id=manuscript_id)
            detail = numbers_ops.manuscript_detail(conn, manuscript_id)
        finally:
            conn.close()
        if detail is None:
            raise HTTPException(status_code=404, detail=f"稿件 {manuscript_id} 不存在")
        return detail

    def _claim_for_manuscript(conn, manuscript_id: int, claim_id: int) -> dict[str, Any]:
        claim = numbers_repo.get_claim(conn, claim_id)
        if claim is None or int(claim["manuscript_id"]) != manuscript_id:
            raise HTTPException(
                status_code=404, detail=f"稿件 {manuscript_id} 下没有数字主张 {claim_id}"
            )
        return claim

    @app.post(
        "/api/manuscripts/{manuscript_id}/claims/{claim_id}/confirm",
        response_model=ClaimRow,
        tags=["数字溯源"],
    )
    def api_confirm_claim(
        manuscript_id: int, claim_id: int, payload: ConfirmClaimRequest
    ) -> dict[str, Any]:
        conn = db()
        try:
            _claim_for_manuscript(conn, manuscript_id, claim_id)
            return numbers_ops.confirm_claim(
                conn,
                claim_id,
                table_path=payload.table_path,
                sheet=payload.sheet,
                cell=payload.cell,
                script_path=payload.script_path,
                input_paths=payload.input_paths,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.post(
        "/api/manuscripts/{manuscript_id}/claims/{claim_id}/unbind",
        response_model=ClaimRow,
        tags=["数字溯源"],
    )
    def api_unbind_claim(manuscript_id: int, claim_id: int) -> dict[str, Any]:
        conn = db()
        try:
            _claim_for_manuscript(conn, manuscript_id, claim_id)
            return numbers_repo.unbind_claim(conn, claim_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get(
        "/api/manuscripts/{manuscript_id}/claims/{claim_id}/provenance",
        response_model=ClaimRow,
        tags=["数字溯源"],
    )
    def api_claim_provenance(manuscript_id: int, claim_id: int) -> dict[str, Any]:
        conn = db()
        try:
            return _claim_for_manuscript(conn, manuscript_id, claim_id)
        finally:
            conn.close()

    @app.post(
        "/api/manuscripts/{manuscript_id}/staleness",
        response_model=StalenessResult,
        tags=["数字溯源"],
    )
    def api_check_staleness(manuscript_id: int) -> StalenessResult:
        conn = db()
        try:
            if numbers_repo.get_manuscript(conn, manuscript_id) is None:
                raise HTTPException(status_code=404, detail=f"稿件 {manuscript_id} 不存在")
            stale = numbers_repo.refresh_staleness(conn, manuscript_id=manuscript_id)
        finally:
            conn.close()
        return StalenessResult(manuscript_id=manuscript_id, stale_count=len(stale), stale=stale)

    @app.post(
        "/api/manuscripts/{manuscript_id}/crosscheck",
        response_model=CrosscheckResponse,
        tags=["数字溯源"],
    )
    def api_crosscheck(manuscript_id: int) -> CrosscheckResponse:
        conn = db()
        try:
            result = numbers_ops.run_crosscheck(
                conn,
                manuscript_id,
                work_dir=resolved_work,
                crosscheck_root=resolved_crosscheck,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except CrosscheckError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        finally:
            conn.close()
        return CrosscheckResponse(**result)

    @app.get("/api/pending", response_model=PendingResponse, tags=["待处理"])
    def api_pending() -> dict[str, Any]:
        conn = db()
        try:
            return numbers_ops.pending(conn)
        finally:
            conn.close()

    # ---- D3：一键核对稿件 + 审计包导出 ----

    @app.post(
        "/api/manuscripts/{manuscript_id}/review",
        response_model=ReviewReport,
        tags=["数字溯源"],
    )
    def api_review_manuscript(manuscript_id: int) -> dict[str, Any]:
        conn = db()
        try:
            return review_ops.run_review(
                conn,
                manuscript_id,
                work_dir=resolved_work,
                crosscheck_root=resolved_crosscheck,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @app.get("/api/manuscripts/{manuscript_id}/audit-package", tags=["数字溯源"])
    def api_download_audit_package(manuscript_id: int) -> FileResponse:
        conn = db()
        try:
            if numbers_repo.get_manuscript(conn, manuscript_id) is None:
                raise HTTPException(status_code=404, detail=f"稿件 {manuscript_id} 不存在")
        finally:
            conn.close()
        package = review_ops.audit_package_path(resolved_work, manuscript_id)
        if not package.is_file():
            raise HTTPException(
                status_code=404, detail="审计包尚未生成，请先对稿件运行「一键核对」"
            )
        return FileResponse(
            package,
            media_type="application/zip",
            filename=f"manuscript_{manuscript_id}_audit_package.zip",
        )

    register_dataset_routes(app, db=db, data_dir=resolved_data)
    register_analysis_routes(
        app, db=db, data_dir=resolved_data, crosscheck_root=resolved_crosscheck
    )
    register_gate_routes(
        app, db=db, data_dir=resolved_data, crosscheck_root=resolved_crosscheck
    )
    register_execution_routes(
        app, db=db, data_dir=resolved_data, crosscheck_root=resolved_crosscheck
    )
    register_file_routes(app, db=db, data_dir=resolved_data)
    register_researchhub_routes(
        app, db=db, data_dir=resolved_data, crosscheck_root=resolved_crosscheck
    )
    register_environment_routes(app, db=db)
    register_report_routes(app, db=db, data_dir=resolved_data)
    register_consistency_routes(app, db=db)
    register_library_routes(app, db=db)
    register_knowledge_routes(app, db=db, data_dir=resolved_data)
    register_registry_routes(app, db=db, data_dir=resolved_data)
    register_modality_routes(
        app, db=db, data_dir=resolved_data, crosscheck_root=resolved_crosscheck
    )
    register_decision_routes(app, db=db)
    register_agent_routes(app, db=db)
    register_citation_routes(app, db=db)
    register_seal_routes(app, db=db)
    register_home_routes(app, db=db, db_path=resolved_db, data_dir=resolved_data)
    register_s6_routes(app, db=db, data_dir=resolved_data, db_path=resolved_db)

    return app
