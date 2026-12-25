"""只读智能体接口描述（MCP 描述文件 + 本地 HTTP 只读数据整形）。只生成，不注册。"""

from __future__ import annotations

from typing import Any

from provenio.api.decision_ops import list_decisions
from provenio.registry import datasets as ds_repo
from provenio.registry import runs as runs_repo

READONLY_TOOLS: list[dict[str, Any]] = [
    {
        "name": "provenio_list_datasets",
        "description": "列出本地数据登记簿中的数据集元数据（不含原始数据行）",
        "method": "GET",
        "path": "/agent/v1/datasets",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "provenio_list_runs",
        "description": "列出分析运行摘要（状态、模块、crosscheck 徽章、时间）",
        "method": "GET",
        "path": "/agent/v1/runs",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200}},
        },
    },
    {
        "name": "provenio_get_run",
        "description": "读取单次分析运行的参数、摘要、结果表与图件清单",
        "method": "GET",
        "path": "/agent/v1/runs/{run_id}",
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": {"type": "integer"}},
            "required": ["run_id"],
        },
    },
    {
        "name": "provenio_list_numbers",
        "description": "列出稿件数字绑定状态（已绑定/可能过期/未绑定），不返回稿件正文",
        "method": "GET",
        "path": "/agent/v1/numbers",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "provenio_list_decisions",
        "description": "列出分析决策账本（为什么这样做、阈值与排除样本依据）",
        "method": "GET",
        "path": "/agent/v1/decisions",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "integer"},
                "dataset_id": {"type": "integer"},
                "limit": {"type": "integer"},
            },
        },
    },
]


def mcp_descriptor(base_url: str = "http://127.0.0.1:8790") -> dict[str, Any]:
    return {
        "schema": "provenio.agent.readonly/0.1",
        "name": "provenio-readonly",
        "description": (
            "Provenio Studio 本地只读接口：数据登记簿、分析运行、数字绑定与决策账本。"
            "不提供写入、上传或删除。"
        ),
        "base_url": base_url,
        "read_only": True,
        "registration": "not_registered; generate-only",
        "tools": READONLY_TOOLS,
    }


def datasets_view(conn) -> dict[str, Any]:
    items = ds_repo.list_datasets(conn)
    return {
        "count": len(items),
        "items": [
            {
                "id": int(item["id"]),
                "name": item["name"],
                "batch": item.get("batch") or "",
                "collected_at": item.get("collected_at") or "",
                "samples": int((item.get("current") or {}).get("rows") or 0),
                "version_count": int(item.get("version_count") or 0),
                "source": item.get("source") or "",
                "license": item.get("license") or "",
                "storage_location": item.get("storage_location") or "",
                "is_offline": bool(item.get("is_offline")),
            }
            for item in items
        ],
    }


def runs_view(conn, limit: int = 50) -> dict[str, Any]:
    items = runs_repo.list_runs(conn, limit=min(max(int(limit), 1), 200))
    return {
        "count": len(items),
        "items": [
            {
                "id": int(item["id"]),
                "dataset_id": int(item["dataset_id"]),
                "recipe_id": item["recipe_id"],
                "recipe_name": item.get("recipe_name") or "",
                "status": item["status"],
                "check_status": (item.get("check") or {}).get("status")
                if isinstance(item.get("check"), dict)
                else None,
                "created_at": item["created_at"],
            }
            for item in items
        ],
    }


def run_detail_view(conn, run_id: int) -> dict[str, Any] | None:
    run = runs_repo.get_run(conn, int(run_id))
    if run is None:
        return None
    check = runs_repo.get_run_check(conn, int(run_id))
    return {
        "id": int(run["id"]),
        "dataset_id": int(run["dataset_id"]),
        "dataset_version_id": run.get("dataset_version_id"),
        "recipe_id": run["recipe_id"],
        "recipe_name": run.get("recipe_name") or "",
        "status": run["status"],
        "params": run.get("params") or {},
        "methods": run.get("methods") or "",
        "summary": run.get("summary") or [],
        "tables": run.get("tables") or [],
        "figures": run.get("figures") or [],
        "warnings": run.get("warnings") or [],
        "check": (
            {
                "status": check.get("status"),
                "verified": check.get("verified"),
                "total": check.get("total"),
            }
            if check
            else None
        ),
        "decisions": list_decisions(conn, run_id=int(run_id), limit=50),
        "created_at": run.get("created_at"),
    }


def numbers_view(conn) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT c.id, c.manuscript_id, m.title AS manuscript_title, c.value_text, c.unit,"
        " c.status, c.stale_reason, c.crosscheck_verdict, c.updated_at"
        " FROM manuscript_claims c JOIN manuscripts m ON m.id=c.manuscript_id"
        " ORDER BY c.id DESC LIMIT 200"
    ).fetchall()
    items = [dict(row) for row in rows]
    counts = {"confirmed": 0, "stale": 0, "unbound": 0}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {"count": len(items), "counts": counts, "items": items}


def decisions_view(
    conn, *, run_id: int | None = None, dataset_id: int | None = None, limit: int = 100
) -> dict[str, Any]:
    items = list_decisions(conn, run_id=run_id, dataset_id=dataset_id, limit=limit)
    return {"count": len(items), "items": items}
