"""OmicsFlow 外部命令适配器（差异分析引擎，Studio 不重写）。

契约（2026-12-16 实测 OmicsFlow 0.1.0）：
  命令行  `omicsflow differential --counts counts.tsv --observations observations.tsv \
            --contrasts contrasts.yaml --out <dir> --alpha <a>`
  输出    `<dir>/differential/<contrast_id>.tsv`（gene_id、gene_name、baseMean、
          log2FoldChange、lfcSE、stat、pvalue、padj）
          `<dir>/engine.json`（引擎版本、对比列表、显著个数）
退出码非零时 stderr 第一行是中文错误，原样上报给作者。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pandas as pd
import yaml


class OmicsflowError(RuntimeError):
    """调用 OmicsFlow 失败或输出不符合契约。"""


def omicsflow_repo() -> Path:
    """OmicsFlow 仓库根：OMICSFLOW_REPO → 仓库旁的 ../omicsflow。"""
    env = os.environ.get("OMICSFLOW_REPO")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[2].parent / "omicsflow"


def candidate_repos() -> list[Path]:
    repos: list[Path] = []
    env_repo = os.environ.get("OMICSFLOW_REPO")
    if env_repo:
        repos.append(Path(env_repo).expanduser())
    sibling = Path(__file__).resolve().parents[2].parent / "omicsflow"
    if sibling not in repos:
        repos.append(sibling)
    return repos


def candidate_executables() -> list[list[str]]:
    """统一的候选启动命令顺序（differential / 组学模态 / validate / gate 共用）：
    OMICSFLOW_BIN → OMICSFLOW_REPO 与 ../omicsflow 的 .venv → PATH 中的 omicsflow。
    """
    candidates: list[list[str]] = []
    env_bin = os.environ.get("OMICSFLOW_BIN")
    if env_bin:
        candidates.append([str(Path(env_bin).expanduser())])
    for repo in candidate_repos():
        venv_bin = repo / ".venv" / "bin" / "omicsflow"
        if venv_bin.is_file():
            candidates.append([str(venv_bin)])
        venv_python = repo / ".venv" / "bin" / "python"
        if venv_python.is_file():
            candidates.append([str(venv_python), "-m", "omicsflow"])
    which_bin = shutil.which("omicsflow")
    if which_bin:
        candidates.append([which_bin])
    return candidates


def find_executable(explicit: str | None = None) -> list[str] | None:
    if explicit:
        return [explicit]
    for command in candidate_executables():
        if Path(command[0]).expanduser().is_file():
            return command
    return None


def run_differential(
    counts_path: str | Path,
    observations: pd.DataFrame,
    contrast: dict[str, str],
    out_dir: str | Path,
    *,
    alpha: float = 0.1,
    executable: str | None = None,
    timeout: int = 900,
) -> dict[str, Any]:
    """调用 OmicsFlow 跑单个对比；返回结果表路径与引擎信息。

    contrast: {"id", "variable", "reference", "target"}；observations: 含 sample 列与分组列。
    """
    command = find_executable(executable)
    if command is None:
        raise OmicsflowError(
            "找不到 OmicsFlow：请把 OMICSFLOW_BIN 指向 omicsflow 可执行文件，"
            "或在库旁保留 ../omicsflow 仓库"
        )
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    counts_file = Path(counts_path).resolve()
    observations_file = out / "observations.tsv"
    contrast_file = out / "contrasts.yaml"
    frame = observations.copy()
    frame.columns = [str(c) for c in frame.columns]
    if "sample" not in frame.columns:
        frame = frame.rename(columns={frame.columns[0]: "sample"})
    frame.to_csv(observations_file, sep="\t", index=False)
    contrast_file.write_text(
        yaml.safe_dump(
            {
                "contrasts": [
                    {
                        "id": contrast["id"],
                        "comparison": [
                            contrast["variable"],
                            contrast["reference"],
                            contrast["target"],
                        ],
                    }
                ]
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    kwargs: dict[str, Any] = {}
    if command[0] == executable and isinstance(executable, str) and executable.endswith(".py"):
        pass
    cmd = [
        *command,
        "differential",
        "--counts",
        str(counts_file),
        "--observations",
        str(observations_file),
        "--contrasts",
        str(contrast_file),
        "--out",
        str(out),
        "--alpha",
        str(alpha),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kwargs)
    except FileNotFoundError as exc:
        raise OmicsflowError(f"无法启动 OmicsFlow：{exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise OmicsflowError(f"OmicsFlow 超时（{timeout} 秒）") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        message = detail[0] if detail else f"退出码 {proc.returncode}"
        raise OmicsflowError(f"OmicsFlow 差异分析失败：{message}")
    result_file = out / "differential" / f"{contrast['id']}.tsv"
    if not result_file.is_file():
        raise OmicsflowError(f"OmicsFlow 没有写出预期结果表：differential/{contrast['id']}.tsv")
    engine_file = out / "engine.json"
    engine: dict[str, Any] = {}
    if engine_file.is_file():
        try:
            engine = json.loads(engine_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            engine = {}
    return {
        "result_file": str(result_file),
        "engine_file": str(engine_file) if engine_file.is_file() else None,
        "engine": engine,
        "stdout": proc.stdout,
        "command": cmd,
    }
