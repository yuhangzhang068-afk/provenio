"""底座一致性状态：数据集、分析运行、图件、报告各自「已核对 / 已过期」的真实来源。

判定规则（全部来自数据库当前记录，不依赖任何真实稿件或结果表）：
- 分析运行：输入哈希与数据集当前版本一致 → 已核对；不一致 → 已过期；失败/运行中照实显示。
- 图件：来自运行则跟随该运行；来自快速出图则看其绑定的数据版本是否为当前版本。
- 报告：引用的任一运行已过期/失败 → 已过期；否则已核对。
- 数据集：下游有已过期运行或图件 → 已过期（附数量与版本）；否则已核对。
"""

from __future__ import annotations

import json
from typing import Any

ENTITY_LABELS = {"verified": "已核对", "stale": "已过期", "failed": "失败", "running": "运行中"}


def _entry(status: str, reason: str, *, audit_logged: bool = False) -> dict[str, Any]:
    return {
        "status": status,
        "label": ENTITY_LABELS.get(status, status),
        "reason": reason,
        "audit_logged": audit_logged,
    }


def _current_versions(conn) -> dict[int, dict[str, Any]]:
    rows = conn.execute(
        "SELECT v.id, v.dataset_id, v.version_no, v.sha256 FROM dataset_versions v"
        " JOIN (SELECT dataset_id, MAX(version_no) AS max_no FROM dataset_versions"
        "       GROUP BY dataset_id) m"
        " ON m.dataset_id = v.dataset_id AND m.max_no = v.version_no"
    ).fetchall()
    return {
        int(row["dataset_id"]): {
            "version_id": int(row["id"]),
            "version_no": int(row["version_no"]),
            "sha256": row["sha256"],
        }
        for row in rows
    }


def compute(conn) -> dict[str, Any]:
    current = _current_versions(conn)
    run_rows = conn.execute(
        "SELECT id, dataset_id, dataset_version_id, status, input_sha256 FROM analysis_runs"
        " ORDER BY id DESC"
    ).fetchall()
    audit_rows = conn.execute(
        "SELECT entity_id FROM audit_log WHERE entity_type = 'analysis_run'"
        " AND action IN ('completed', 'failed')"
    ).fetchall()
    audited_runs = {int(row["entity_id"]) for row in audit_rows}

    runs: dict[str, dict[str, Any]] = {}
    for row in run_rows:
        run_id = int(row["id"])
        dataset_id = int(row["dataset_id"])
        status = str(row["status"])
        audited = run_id in audited_runs
        if status != "ok":
            reason = "运行失败，未产出可用结果" if status == "failed" else "仍在运行"
            runs[str(run_id)] = _entry(status, reason, audit_logged=audited)
            continue
        cur = current.get(dataset_id)
        if cur is None:
            runs[str(run_id)] = _entry(
                "stale", "数据集已不存在，结果无法复核", audit_logged=audited
            )
        elif row["input_sha256"] == cur["sha256"]:
            runs[str(run_id)] = _entry(
                "verified",
                f"输入与数据集当前版本 v{cur['version_no']} 一致，结果已入账",
                audit_logged=audited,
            )
        else:
            runs[str(run_id)] = _entry(
                "stale",
                f"数据集已更新到 v{cur['version_no']}，此结果基于旧版本，需要重跑",
                audit_logged=audited,
            )

    figures: dict[str, dict[str, Any]] = {}
    figure_rows = conn.execute(
        "SELECT id, source, dataset_id, dataset_version_id, run_id FROM figures ORDER BY id DESC"
    ).fetchall()
    for row in figure_rows:
        figure_id = int(row["id"])
        if row["source"] == "run" and row["run_id"] is not None:
            run_status = runs.get(str(int(row["run_id"])))
            if run_status is None:
                figures[str(figure_id)] = _entry("stale", "来源运行记录已删除")
            else:
                figures[str(figure_id)] = {
                    **run_status,
                    "reason": f"来自运行 #{int(row['run_id'])}：{run_status['reason']}",
                }
            continue
        dataset_id = row["dataset_id"]
        if dataset_id is None:
            figures[str(figure_id)] = _entry("verified", "未绑定数据集")
            continue
        cur = current.get(int(dataset_id))
        if cur is None:
            figures[str(figure_id)] = _entry("stale", "数据集已不存在")
        elif (
            row["dataset_version_id"] is not None
            and int(row["dataset_version_id"]) == cur["version_id"]
        ):
            figures[str(figure_id)] = _entry("verified", f"使用数据集当前版本 v{cur['version_no']}")
        else:
            figures[str(figure_id)] = _entry(
                "stale", f"数据集已更新到 v{cur['version_no']}，此图基于旧版本，需要重绘"
            )

    reports: dict[str, dict[str, Any]] = {}
    report_rows = conn.execute("SELECT id, run_ids_json FROM reports ORDER BY id DESC").fetchall()
    for row in report_rows:
        report_id = int(row["id"])
        try:
            run_ids = [int(x) for x in (json.loads(row["run_ids_json"] or "[]") or [])]
        except (TypeError, ValueError):
            run_ids = []
        stale_runs = [
            rid for rid in run_ids if runs.get(str(rid), {}).get("status") in ("stale", "failed")
        ]
        if stale_runs:
            listed = "、".join(f"#{rid}" for rid in stale_runs)
            reports[str(report_id)] = _entry(
                "stale", f"引用的运行 {listed} 已过期或失败，需要重新生成"
            )
        else:
            reports[str(report_id)] = _entry("verified", "引用的运行都与当前数据一致")

    datasets: dict[str, dict[str, Any]] = {}
    dataset_rows = conn.execute("SELECT id FROM datasets ORDER BY id DESC").fetchall()
    for row in dataset_rows:
        dataset_id = int(row["id"])
        cur = current.get(dataset_id)
        stale_runs = sum(
            1
            for key, item in runs.items()
            if item["status"] == "stale"
            and int(
                conn.execute(
                    "SELECT dataset_id FROM analysis_runs WHERE id = ?", (int(key),)
                ).fetchone()["dataset_id"]
            )
            == dataset_id
        )
        stale_figures = sum(
            1
            for key, item in figures.items()
            if item["status"] == "stale"
            and int(
                conn.execute("SELECT dataset_id FROM figures WHERE id = ?", (int(key),)).fetchone()[
                    "dataset_id"
                ]
                or 0
            )
            == dataset_id
        )
        stale_total = stale_runs + stale_figures
        if cur is None:
            datasets[str(dataset_id)] = _entry("stale", "数据集没有可用版本")
        elif stale_total > 0:
            datasets[str(dataset_id)] = _entry(
                "stale",
                f"下游有 {stale_total} 项结果或图件基于旧版本，需要重跑"
                f"（当前 v{cur['version_no']}）",
            )
        else:
            datasets[str(dataset_id)] = _entry(
                "verified", f"下游结果与当前版本 v{cur['version_no']} 一致"
            )

    summary = {"verified": 0, "stale": 0, "failed": 0, "running": 0}
    for group in (datasets, runs, figures, reports):
        for item in group.values():
            if item["status"] in summary:
                summary[item["status"]] += 1
    return {
        "datasets": datasets,
        "runs": runs,
        "figures": figures,
        "reports": reports,
        "summary": summary,
    }
