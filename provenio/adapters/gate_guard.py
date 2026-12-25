"""分析前数据门禁：BioDataGuard CLI / OmicsFlow validate / 内置轻量检查。"""

from __future__ import annotations

import csv
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from provenio.adapters import omicsflow, tabular


class GateError(RuntimeError):
    """门禁调用失败。"""


def _guard_root() -> Path | None:
    env = os.environ.get("BIODATAGUARD_ROOT")
    candidates = []
    if env:
        candidates.append(Path(env).expanduser())
    repo = Path(__file__).resolve().parents[2]
    work_root = repo.parent.parent
    candidates += [
        work_root / "BioDataGuard",
        work_root / "BioDataGuard_v2",
        repo.parent / "BioDataGuard",
        repo.parent / "BioDataGuard_v2",
    ]
    for candidate in candidates:
        if (candidate / "biodataguard" / "cli.py").is_file():
            return candidate
    return None


def probe_biodataguard() -> dict[str, Any]:
    if os.environ.get("BIODATAGUARD_CMD"):
        return {"available": True, "command": os.environ["BIODATAGUARD_CMD"], "root": ""}
    root = _guard_root()
    if root is None:
        return {
            "available": False,
            "command": "",
            "root": "",
            "reason": "未找到 BioDataGuard 命令行",
        }
    python = root / ".venv" / "bin" / "python"
    exe = str(python) if python.is_file() else "python"
    return {
        "available": True,
        "command": f"{exe} -m biodataguard.cli",
        "root": str(root),
        "python": exe,
    }


def run_biodataguard(
    config_path: str | Path, out_dir: str | Path, timeout: int = 600
) -> dict[str, Any]:
    config = Path(config_path).expanduser()
    if not config.is_file():
        raise GateError(f"BioDataGuard 配置文件不存在：{config}")
    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    probe = probe_biodataguard()
    if not probe["available"]:
        raise GateError(probe.get("reason") or "BioDataGuard 不可用")
    explicit = os.environ.get("BIODATAGUARD_CMD")
    if explicit:
        args = explicit.split() + ["run", "--config", str(config), "--out", str(out)]
        cwd = None
        env = os.environ.copy()
    else:
        root = Path(probe["root"])
        args = [
            str(probe.get("python") or "python"),
            "-m",
            "biodataguard.cli",
            "run",
            "--config",
            str(config),
            "--out",
            str(out),
        ]
        cwd = str(root)
        env = {
            **os.environ,
            "PYTHONPATH": str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""),
        }
    started = time.time()
    proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
    duration_ms = int((time.time() - started) * 1000)
    issues: list[dict[str, str]] = []
    issues_csv = out / "issues.csv"
    if issues_csv.is_file():
        with issues_csv.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                issues.append({str(k): str(v or "") for k, v in row.items() if k})
    severe = [
        i
        for i in issues
        if "严重" in (i.get("严重等级") or "") or "critical" in (i.get("severity") or "").lower()
    ]
    status = "failed" if severe else ("warnings" if issues else "passed")
    if proc.returncode != 0 and not issues:
        status = "failed"
    coverage = []
    cov_csv = out / "coverage_matrix.csv"
    if cov_csv.is_file():
        with cov_csv.open(encoding="utf-8-sig", newline="") as handle:
            coverage = [dict(row) for row in csv.DictReader(handle)][:50]
    checks = [
        {
            "id": "biodataguard_issues",
            "label": "样本/数据层一致性问题",
            "status": "failed" if severe else ("warnings" if issues else "passed"),
            "detail": f"共 {len(issues)} 条问题，其中严重 {len(severe)} 条",
        },
        {
            "id": "biodataguard_returncode",
            "label": "命令行退出码",
            "status": "passed" if proc.returncode == 0 else "failed",
            "detail": f"退出码 {proc.returncode}",
        },
    ]
    return {
        "engine": "biodataguard",
        "status": status,
        "issues": issues[:100],
        "issue_count": len(issues),
        "severe_count": len(severe),
        "coverage": coverage,
        "checks": checks,
        "report_path": str(out / "report.html") if (out / "report.html").is_file() else "",
        "output_dir": str(out),
        "duration_ms": duration_ms,
        "returncode": int(proc.returncode),
        "stderr_tail": (proc.stderr or "").strip().splitlines()[-3:],
    }


def run_omicsflow_validate(project_dir: str | Path, timeout: int = 300) -> dict[str, Any]:
    directory = Path(project_dir).expanduser()
    if not (directory / "project.yaml").is_file():
        raise GateError("OmicsFlow validate 需要包含 project.yaml 的项目目录")
    binary = omicsflow.find_executable()
    if not binary:
        raise GateError("未找到 OmicsFlow 可执行文件")
    started = time.time()
    proc = subprocess.run(
        [*binary, "validate", "--dir", str(directory)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    duration_ms = int((time.time() - started) * 1000)
    lines = [line for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()]
    if proc.returncode == 0:
        status = "passed"
    elif proc.returncode == 3:
        status = "failed"
    else:
        status = "failed"
    return {
        "engine": "omicsflow_validate",
        "status": status,
        "issues": [],
        "issue_count": max(0, len(lines) - 1) if status == "failed" else 0,
        "severe_count": 1 if status == "failed" else 0,
        "coverage": [],
        "checks": [
            {
                "id": "omicsflow_validate",
                "label": "OmicsFlow 输入校验",
                "status": status,
                "detail": "; ".join(lines[-3:]) or f"退出码 {proc.returncode}",
            }
        ],
        "report_path": "",
        "output_dir": str(directory),
        "duration_ms": duration_ms,
        "returncode": int(proc.returncode),
        "stderr_tail": lines[-5:],
    }


def run_builtin_gate(table_path: str | Path, group_column: str = "") -> dict[str, Any]:
    """没有外部门禁时的轻量内置检查；明确标注引擎为 builtin_table，不冒充 BioDataGuard。"""
    path = Path(table_path).expanduser()
    if not path.is_file():
        raise GateError(f"数据文件不存在：{path}")
    started = time.time()
    fmt = tabular.detect_format(path.name)
    frame = tabular.read_table_file(str(path), fmt)
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []

    def add(check_id: str, label: str, ok: bool, detail: str, level: str = "严重") -> None:
        checks.append(
            {
                "id": check_id,
                "label": label,
                "status": "passed" if ok else "failed",
                "detail": detail,
            }
        )
        if not ok:
            issues.append({"规则": check_id, "严重等级": level, "问题描述": detail})

    add(
        "non_empty",
        "数据非空",
        len(frame) > 0 and len(frame.columns) > 0,
        f"{len(frame)} 行 × {len(frame.columns)} 列",
    )
    columns = [str(c) for c in frame.columns]
    if group_column:
        if group_column in columns:
            counts = frame[group_column].astype(str).value_counts(dropna=False)
            small = [f"{k}({int(v)})" for k, v in counts.items() if int(v) < 2]
            add(
                "group_sizes",
                "每组至少 2 个样本",
                len(counts) >= 2 and not small,
                f"分组 {len(counts)} 组；偏小：{', '.join(small) if small else '无'}",
            )
            missing = int(frame[group_column].isna().sum())
            add("group_missing", "分组无空值", missing == 0, f"空值 {missing} 个")
        else:
            add("group_column", "分组列存在", False, f"找不到分组列：{group_column}")
    id_col = next(
        (c for c in columns if c.lower() in {"sample_id", "sample", "样本编号", "样本id"}), None
    )
    if id_col:
        dup = int(frame[id_col].duplicated().sum())
        add("duplicate_ids", "样本编号唯一", dup == 0, f"重复 {dup} 个")
    numeric = frame.select_dtypes("number")
    nan_cells = int(numeric.isna().sum().sum()) if len(numeric.columns) else 0
    total_cells = int(numeric.size) or 1
    ratio = nan_cells / total_cells
    checks.append(
        {
            "id": "missing_values",
            "label": "数值缺失率",
            "status": "warning" if ratio > 0.2 else "passed",
            "detail": f"{nan_cells}/{total_cells}（{ratio:.1%}）",
        }
    )
    severe = any(i.get("严重等级") == "严重" for i in issues)
    status = "failed" if severe else ("warnings" if issues or ratio > 0.2 else "passed")
    return {
        "engine": "builtin_table",
        "status": status,
        "issues": issues,
        "issue_count": len(issues),
        "severe_count": len(issues),
        "coverage": [],
        "checks": checks,
        "report_path": "",
        "output_dir": str(path.parent),
        "duration_ms": int((time.time() - started) * 1000),
        "returncode": 0,
        "stderr_tail": [],
    }


def run_gate(
    *,
    mode: str = "auto",
    config_path: str = "",
    project_dir: str = "",
    table_path: str = "",
    group_column: str = "",
    out_dir: str | Path = "",
) -> dict[str, Any]:
    """按顺序选择门禁：显式 biodataguard / omicsflow / builtin；auto 时优先可用外部工具。"""
    if mode == "biodataguard" or (mode == "auto" and config_path):
        out = out_dir or (Path(config_path).parent / "gate_out")
        return run_biodataguard(config_path, out)
    if mode == "omicsflow" or (
        mode == "auto" and project_dir and Path(project_dir, "project.yaml").is_file()
    ):
        return run_omicsflow_validate(project_dir)
    if table_path:
        return run_builtin_gate(table_path, group_column)
    raise GateError("没有可用的门禁输入：请提供 BioDataGuard 配置、OmicsFlow 项目目录或表格文件")
