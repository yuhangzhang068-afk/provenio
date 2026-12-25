"""OmicsFlow gate 公开数据集适配器（S3-W11）。

设计目标：Studio 的「示例公开数据集」入口优先读取 OmicsFlow 的 gate 数据集清单
（`omicsflow/datasets/gate_registry.json` 与 `omicsflow gate --help`）；
当对方尚未就绪时，不伪造真实数据集，而是返回带明确标注的**合成占位数据集**，
界面、接口与报告都写明「合成占位，gate 尚未就绪」。

2026-12-16 实测：../omicsflow 0.1.0 没有 `gate` 子命令，也没有
`omicsflow/datasets/gate_registry.json`，因此当前走占位分支。

真实 gate registry 的字段结构尚未冻结（文件不存在，未验证）：这里采用宽松解析，
支持顶层列表或 `{"datasets": [...]}`，条目读取 id/name/description/organism/samples/files。
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from provenio.adapters import omicsflow

PLACEHOLDER_ID = "provenio-synthetic-placeholder"
PLACEHOLDER_REASON = (
    "OmicsFlow gate 尚未就绪（未找到 datasets/gate_registry.json 或 gate 子命令），"
    "当前展示合成占位数据集；数据为固定随机种子生成的 RNA-seq 计数矩阵，不是真实公开数据。"
)


class GateError(RuntimeError):
    """gate 适配器自身错误。"""


def candidate_repos() -> list[Path]:
    """候选 OmicsFlow 仓库目录（不对外暴露绝对路径）。"""
    repos: list[Path] = []
    env_repo = os.environ.get("OMICSFLOW_REPO")
    if env_repo:
        repos.append(Path(env_repo).expanduser())
    env_bin = os.environ.get("OMICSFLOW_BIN")
    if env_bin:
        binary = Path(env_bin).expanduser()
        if binary.parts:
            # ../omicsflow/.venv/bin/omicsflow → 仓库根
            repos.append(binary.parents[3] if len(binary.parents) > 3 else binary.parent)
            repos.append(binary.parent)
    sibling = Path(__file__).resolve().parents[2].parent / "omicsflow"
    repos.append(sibling)
    unique: list[Path] = []
    for repo in repos:
        if repo not in unique:
            unique.append(repo)
    return unique


def _registry_path(repo: Path) -> Path | None:
    for candidate in (
        repo / "omicsflow" / "datasets" / "gate_registry.json",
        repo / "datasets" / "gate_registry.json",
    ):
        if candidate.is_file():
            return candidate
    return None


def _gate_command_supported(repo: Path | None, executable: str | None) -> tuple[bool, str]:
    """运行 `<omicsflow> gate --help` 判断对方是否实现了 gate 子命令。"""
    command: list[str] | None = None
    if repo is not None:
        venv_bin = repo / ".venv" / "bin" / "omicsflow"
        if venv_bin.is_file():
            command = [str(venv_bin)]
    if command is None:
        command = omicsflow.find_executable(executable)
    if command is None:
        return False, "找不到 OmicsFlow 可执行文件"
    try:
        proc = subprocess.run(
            [*command, "gate", "--help"], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"无法运行 omicsflow gate --help：{type(exc).__name__}"
    if proc.returncode == 0:
        return True, ""
    output = (proc.stderr or proc.stdout or "").strip().splitlines()
    first = output[0] if output else f"退出码 {proc.returncode}"
    return False, f"omicsflow gate --help 返回 {proc.returncode}：{first[:160]}"


def gate_status(
    *,
    repo: str | Path | None = None,
    executable: str | None = None,
    probe_command: bool = True,
) -> dict[str, Any]:
    """探测 gate 就绪状态；不返回任何本机绝对路径。"""
    repos = [Path(repo).expanduser()] if repo else candidate_repos()
    found_repo: Path | None = None
    registry: Path | None = None
    for candidate in repos:
        if not candidate.is_dir():
            continue
        if found_repo is None:
            found_repo = candidate
        registry = _registry_path(candidate)
        if registry is not None:
            found_repo = candidate
            break
    if probe_command:
        command_ok, command_detail = _gate_command_supported(found_repo, executable)
    else:
        command_ok, command_detail = False, "未探测 gate 子命令"
    registry_ok = registry is not None
    reasons: list[str] = []
    if not registry_ok:
        reasons.append("未找到 omicsflow/datasets/gate_registry.json")
    if not command_ok:
        reasons.append(command_detail or "omicsflow gate 子命令不可用")
    ready = registry_ok and command_ok
    return {
        "ready": ready,
        "repo_found": found_repo is not None,
        "registry_found": registry_ok,
        "command_supported": command_ok,
        "reason": "" if ready else "；".join(reasons),
        "_registry_path": registry,
    }


def parse_gate_registry(data: Any) -> list[dict[str, Any]]:
    """宽松解析 gate_registry.json（真实结构未冻结，未验证）。"""
    if isinstance(data, (str, Path)):
        payload = json.loads(Path(data).read_text(encoding="utf-8"))
    else:
        payload = data
    if isinstance(payload, dict):
        if "datasets" not in payload and "items" not in payload:
            raise GateError("gate_registry.json 缺少 datasets 列表")
        raw_items = payload.get("datasets") or payload.get("items") or []
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raise GateError("gate_registry.json 顶层必须是对象或数组")
    items: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            continue
        raw_id = str(raw.get("id") or raw.get("dataset_id") or f"gate-{index + 1}")
        name = str(raw.get("name") or raw.get("title") or raw_id)
        files = raw.get("files") or []
        if isinstance(files, dict):
            files = [{"role": key, "path": str(value)} for key, value in files.items()]
        items.append(
            {
                "id": raw_id,
                "name": name,
                "kind": "omicsflow_gate",
                "placeholder": False,
                "ready": True,
                "provider": str(raw.get("provider") or raw.get("source") or "OmicsFlow gate"),
                "description": str(raw.get("description") or ""),
                "organism": str(raw.get("organism") or ""),
                "samples": raw.get("samples"),
                "files": files if isinstance(files, list) else [],
            }
        )
    return items


def placeholder_item() -> dict[str, Any]:
    return {
        "id": PLACEHOLDER_ID,
        "name": "合成占位：两组 RNA-seq 计数矩阵",
        "kind": "synthetic_placeholder",
        "placeholder": True,
        "ready": True,
        "provider": "Provenio 合成占位（固定随机种子）",
        "description": (
            "Control / Treat 各 3 个样本、24 个基因的合成计数矩阵与样本分组表，"
            "含 6 个预设差异基因（3 上调、3 下调），"
            "用于打通「登记 → 差异分析 → 报告 → 交付包」全流程。"
        ),
        "organism": "合成数据（非真实物种）",
        "samples": 6,
        "files": [
            {"role": "counts", "name": "placeholder_counts.csv"},
            {"role": "design", "name": "placeholder_design.csv"},
        ],
        "not_ready_reason": PLACEHOLDER_REASON,
    }


def catalog(*, repo: str | Path | None = None, executable: str | None = None) -> dict[str, Any]:
    """公开数据集目录：gate 就绪返回真实清单，否则返回带标注的合成占位。"""
    status = gate_status(repo=repo, executable=executable)
    source = "omicsflow_gate"
    reason = ""
    items: list[dict[str, Any]] = []
    if status["ready"]:
        try:
            parsed = parse_gate_registry(status["_registry_path"])
        except (GateError, OSError, json.JSONDecodeError) as exc:
            parsed = []
            reason = f"gate_registry.json 无法解析：{exc}"
        if parsed:
            items = parsed
        else:
            reason = reason or "gate_registry.json 里没有可用的数据集条目"
    if not items:
        source = "synthetic_placeholder"
        reason = reason or (
            f"OmicsFlow gate 尚未就绪：{status['reason']}。已改用合成占位数据集并明确标注。"
        )
        items = [placeholder_item()]
    return {
        "ready": source == "omicsflow_gate",
        "source": source,
        "reason": reason,
        "placeholder": source == "synthetic_placeholder",
        "count": len(items),
        "items": items,
    }


def build_placeholder_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """生成固定随机种子的合成计数矩阵与样本分组表（不是真实数据）。"""
    rng = np.random.default_rng(20261216)
    samples = ["Control_1", "Control_2", "Control_3", "Treat_1", "Treat_2", "Treat_3"]
    n_genes = 24
    base_means = rng.uniform(40, 400, size=n_genes)
    counts: list[list[int]] = []
    for index in range(n_genes):
        mean = float(base_means[index])
        if index < 3:  # 上调
            treat_factor = 8.0
        elif index < 6:  # 下调
            treat_factor = 0.125
        else:
            treat_factor = 1.0
        row = []
        for sample in samples:
            factor = treat_factor if sample.startswith("Treat") else 1.0
            row.append(int(rng.poisson(mean * factor)))
        counts.append(row)
    gene_ids = [f"Gene_{i + 1:02d}" for i in range(n_genes)]
    counts_df = pd.DataFrame(counts, columns=samples)
    counts_df.insert(0, "gene_id", gene_ids)
    design_df = pd.DataFrame(
        {
            "sample": samples,
            "group": ["Control", "Control", "Control", "Treat", "Treat", "Treat"],
        }
    )
    return counts_df, design_df


__all__ = [
    "GateError",
    "PLACEHOLDER_ID",
    "PLACEHOLDER_REASON",
    "build_placeholder_tables",
    "candidate_repos",
    "catalog",
    "gate_status",
    "parse_gate_registry",
    "placeholder_item",
]
