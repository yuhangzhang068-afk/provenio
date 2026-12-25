"""执行记录（S3-W12）：运行退出码、脚本快照、参数、输入哈希与产物清单。

执行记录页把运行元数据、执行字段和 `runs/<id>/` 里的真实文件清单合并展示。
早于迁移 13 的旧运行没有执行字段，如实标 legacy 并用运行状态推断退出码。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from provenio.registry import runs as runs_repo


class ExecutionError(RuntimeError):
    """执行记录查询失败。"""


def _mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return ""


def _artifact_kind(rel: str) -> str:
    if rel.startswith("tables/"):
        return "结果表"
    if rel.startswith("figures/"):
        return "图件"
    if rel.startswith("_inputs/"):
        return "输入副本（临时）"
    if rel.endswith(".log"):
        return "运行日志"
    if rel in ("params.json", "result.json", "run_info.json", "engine.json"):
        return "配置与元数据"
    if rel.startswith("crosscheck/"):
        return "核对包（临时）"
    return "临时文件"


def _run_dir_files(data_dir: Path, run_id: int) -> list[dict[str, Any]]:
    run_dir = data_dir / "runs" / str(int(run_id))
    items: list[dict[str, Any]] = []
    if not run_dir.is_dir():
        return items
    for path in sorted(run_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(run_dir).as_posix()
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        items.append(
            {
                "rel_path": rel,
                "name": path.name,
                "kind": _artifact_kind(rel),
                "size_bytes": int(size),
                "modified_at": _mtime(path),
                "link": f"/api/runs/{int(run_id)}/files/{quote(rel)}",
            }
        )
    return items


def _execution_out(run: dict[str, Any], execution: dict[str, Any] | None) -> dict[str, Any]:
    if execution is None:
        return {
            "run_id": int(run["id"]),
            "exit_code": 0 if run.get("status") == "ok" else -1,
            "script_kind": "module",
            "script": "",
            "command": [],
            "stdout_tail": "",
            "stderr_tail": str(run.get("error") or ""),
            "recorded_at": "",
            "legacy": True,
        }
    return {
        "run_id": int(execution["run_id"]),
        "exit_code": int(execution["exit_code"]),
        "script_kind": str(execution.get("script_kind") or "module"),
        "script": str(execution.get("script") or ""),
        "command": list(execution.get("command") or []),
        "stdout_tail": str(execution.get("stdout_tail") or ""),
        "stderr_tail": str(execution.get("stderr_tail") or ""),
        "recorded_at": str(execution.get("recorded_at") or ""),
        "legacy": False,
    }


def list_executions(conn, data_dir: str | Path, limit: int = 50) -> dict[str, Any]:
    runs = runs_repo.list_runs(conn, limit=limit)
    executions = runs_repo.list_run_executions(conn)
    data_path = Path(data_dir)
    items: list[dict[str, Any]] = []
    for run in runs:
        execution = executions.get(int(run["id"]))
        exec_out = _execution_out(run, execution)
        files = _run_dir_files(data_path, int(run["id"]))
        items.append(
            {
                "id": int(run["id"]),
                "dataset_id": int(run["dataset_id"]),
                "dataset_name": str(run.get("dataset_name") or ""),
                "recipe_id": str(run["recipe_id"]),
                "recipe_name": str(run["recipe_name"]),
                "status": str(run["status"]),
                "exit_code": int(exec_out["exit_code"]),
                "duration_ms": int(run["duration_ms"]),
                "input_sha256": str(run["input_sha256"]),
                "created_at": str(run["created_at"]),
                "table_count": int(run.get("table_count") or 0),
                "figure_count": int(run.get("figure_count") or 0),
                "script_kind": str(exec_out["script_kind"]),
                "artifact_count": len(files),
            }
        )
    return {"count": len(items), "items": items}


def execution_detail(conn, data_dir: str | Path, run_id: int) -> dict[str, Any] | None:
    run = runs_repo.get_run(conn, int(run_id))
    if run is None:
        return None
    execution = runs_repo.get_run_execution(conn, int(run_id))
    artifacts = _run_dir_files(Path(data_dir), int(run_id))
    counts: dict[str, int] = {}
    for item in artifacts:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return {
        "run": run,
        "execution": _execution_out(run, execution),
        "artifacts": artifacts,
        "artifact_counts": counts,
    }


__all__ = ["ExecutionError", "execution_detail", "list_executions"]
