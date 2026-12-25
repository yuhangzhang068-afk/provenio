"""运行记录的文件读取与清理（只读看历史、删除运行）；分析执行全部在 OmicsFlow。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd

from provenio.registry import runs as runs_repo

TABLE_PREVIEW_ROWS = 300


class AnalysisError(ValueError):
    """运行记录或结果文件不存在（中文消息直接展示给作者）。"""


def run_file(data_dir: str | Path, run_id: int, rel_path: str) -> Path:
    base = (Path(data_dir) / "runs" / str(int(run_id))).resolve()
    candidate = (base / rel_path).resolve()
    if not str(candidate).startswith(str(base) + os.sep) and candidate != base:
        raise AnalysisError("文件路径不合法")
    if not candidate.is_file():
        raise AnalysisError(f"结果文件不存在：{rel_path}")
    return candidate


def table_preview(
    conn, data_dir: str | Path, run_id: int, table_name: str, limit: int = TABLE_PREVIEW_ROWS
) -> dict[str, Any]:
    run = runs_repo.get_run(conn, run_id)
    if run is None:
        raise AnalysisError(f"运行记录 {run_id} 不存在")
    entry = next((t for t in run.get("tables", []) if t.get("name") == table_name), None)
    if entry is None:
        raise AnalysisError(f"运行里没有结果表：{table_name}")
    path = run_file(data_dir, run_id, str(entry.get("file")))
    frame = pd.read_csv(path)
    total = int(len(frame))
    shown = frame.head(limit)
    shown = shown.astype(object).where(pd.notna(shown), None)
    return {
        "name": table_name,
        "file": entry.get("file"),
        "columns": [str(c) for c in frame.columns],
        "rows": shown.values.tolist(),
        "total_rows": total,
        "truncated": total > limit,
    }


def delete_run(conn, data_dir: str | Path, run_id: int) -> bool:
    import shutil

    run = runs_repo.get_run(conn, run_id)
    if run is None:
        return False
    runs_repo.delete_run(conn, run_id)
    folder = Path(data_dir) / "runs" / str(int(run_id))
    if folder.exists():
        shutil.rmtree(folder)
    runs_repo.add_audit(conn, "analysis_run", run_id, "deleted", {"recipe": run["recipe_id"]})
    return True


__all__ = ["AnalysisError", "delete_run", "run_file", "table_preview"]
