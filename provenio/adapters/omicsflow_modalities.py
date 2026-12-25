"""OmicsFlow 组学模态适配（R1）：bulk RNA-seq / 16S / 代谢组 / 单细胞 / 空间转录组。

Studio 不重写分析算法；只负责找到已安装的 OmicsFlow（或模块）命令、记录参数与环境、
运行后读取统一交付契约（delivery.json / figures_manifest.json / validation_report.json）。
单细胞与空间转录组契约尚未落地时按 `omicsflow scrna|spatial --input … --group-column … --out …`
约定适配，缺失时给出中文原因，不伪装成功。
"""

from __future__ import annotations

import csv
import os
import shlex
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any

from provenio.adapters import omicsflow
from provenio.adapters.omicsflow_contract import DeliveryContractError, inspect_package

MODALITIES: list[dict[str, Any]] = [
    {
        "id": "bulk_rnaseq",
        "name": "bulk RNA-seq",
        "description": "PyDESeq2 差异分析 + 火山图/MA/热图/PCA + crosscheck",
        "input_hint": "counts 表 + 分组表，或一键通关内置示例",
        "subcommand": "differential",
        "module": "",
    },
    {
        "id": "microbiome_16s",
        "name": "16S 扩增子",
        "description": "群落组成、α/β 多样性、PERMANOVA 与组间差异",
        "input_hint": "OTU/ASV 表 + 分组表",
        "subcommand": "amplicon",
        "module": "",
    },
    {
        "id": "metabolomics",
        "name": "靶向代谢组",
        "description": "代谢物定量、PCA/PLS-DA 与通路富集",
        "input_hint": "代谢物丰度表 + 分组表",
        "subcommand": "metabolomics",
        "module": "",
    },
    {
        "id": "scrna",
        "name": "单细胞 RNA-seq",
        "description": "Scanpy + CellTypist：QC、聚类、UMAP、marker 与组间差异",
        "input_hint": "10x / AnnData 输入目录（含矩阵与分组）",
        "subcommand": "scrna",
        "module": "single_cell",
    },
    {
        "id": "spatial",
        "name": "空间转录组",
        "description": "Squidpy：空间邻域、Moran's I、切片叠加与聚类",
        "input_hint": "Visium / Squidify 缓存目录",
        "subcommand": "spatial",
        "module": "spatial",
    },
]

MODALITY_IDS = [m["id"] for m in MODALITIES]


class ModalityError(RuntimeError):
    """模态运行失败（中文消息直接展示）。"""


class ModalityUnavailable(ModalityError):
    """本机找不到对应命令/模块。"""


def omicsflow_repo() -> Path:
    return omicsflow.omicsflow_repo()


def _main_command() -> list[str] | None:
    """主命令前缀（与 differential / validate / gate 共用同一探测顺序）。"""
    return omicsflow.find_executable()


def _module_package_name(module: str) -> str | None:
    """从 modules/<module>/pyproject.toml 读取包名（不安装、不导入重依赖）。"""
    repo = omicsflow_repo()
    pyproject = repo / "modules" / module / "pyproject.toml"
    if not pyproject.is_file():
        return None
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return None
    in_project = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_project = stripped == "[project]"
            continue
        if in_project and stripped.startswith("name") and "=" in stripped:
            return stripped.split("=", 1)[1].strip().strip("\"'")
    return None


def _explicit_command(modality: str) -> list[str] | None:
    key = f"PROVENIO_OMICSFLOW_{modality.upper()}_CMD"
    raw = os.environ.get(key)
    return shlex.split(raw) if raw else None


def resolve_command(modality: str) -> tuple[list[str] | None, str]:
    """返回 (命令前缀, 不可用原因)。只探测可执行文件与前缀，不跑分析。"""
    meta = next((m for m in MODALITIES if m["id"] == modality), None)
    if meta is None:
        raise ModalityError(f"未知组学模态：{modality}")
    explicit = _explicit_command(modality)
    if explicit:
        return explicit, ""
    main_cmd = _main_command()
    if main_cmd:
        return [*main_cmd, str(meta["subcommand"])], ""
    module = str(meta.get("module") or "")
    if module:
        repo = omicsflow_repo()
        module_dir = repo / "modules" / module
        pkg = _module_package_name(module) if module_dir.is_dir() else None
        if pkg:
            return ["python", "-m", pkg, "run"], ""
    return None, f"未找到 OmicsFlow 命令（{modality}）；请安装 OmicsFlow 或对应模块后重试"


def probe_modalities() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for meta in MODALITIES:
        command, reason = resolve_command(meta["id"])
        out.append(
            {
                **meta,
                "available": command is not None,
                "command": " ".join(command) if command else "",
                "reason": reason,
            }
        )
    return out



TABLE_NAMES = ("table.tsv", "table.csv", "counts.tsv", "counts.csv", "counts_subset.tsv")
OBSERVATION_NAMES = ("observations.tsv", "observations.csv", "samples.tsv", "samples.csv")
NON_SAMPLE_COLUMNS = {"taxonomy", "taxon", "lineage", "label", "description"}
GROUP_COLUMN_NAMES = ("group", "group_name", "condition", "treatment", "class", "category")
SAMPLE_COLUMN_NAMES = ("sample", "sample_id", "sampleid", "sample_name")


def _delimiter(path: Path) -> str:
    return "," if path.suffix.lower() == ".csv" else "\t"


def _find_named(names: dict[str, Path], candidates: tuple[str, ...]) -> Path | None:
    for candidate in candidates:
        if candidate in names:
            return names[candidate]
    return None


def _profile_table(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter=_delimiter(path))
        header = next(reader, [])
        sample_ids = [
            column.strip()
            for column in header[1:]
            if column.strip() and column.strip().lower() not in NON_SAMPLE_COLUMNS
        ]
        features = sum(1 for row in reader if any(cell.strip() for cell in row))
    return {
        "file": path.name,
        "features": features,
        "samples": len(sample_ids),
        "sample_ids": sample_ids,
    }


def _profile_observations(path: Path, group_column: str) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=_delimiter(path))
        columns = [str(column) for column in (reader.fieldnames or [])]
        rows = list(reader)
    lower = {column.strip().lower(): column for column in columns}
    sample_column = next(
        (lower[name] for name in SAMPLE_COLUMN_NAMES if name in lower),
        columns[0] if columns else "",
    )
    chosen_group = group_column if group_column in columns else ""
    if not chosen_group:
        chosen_group = next(
            (lower[name] for name in GROUP_COLUMN_NAMES if name in lower),
            columns[1] if len(columns) > 1 else "",
        )
    samples: list[str] = []
    groups: Counter[str] = Counter()
    for row in rows:
        sample = str(row.get(sample_column) or "").strip()
        if sample:
            samples.append(sample)
        if chosen_group:
            group = str(row.get(chosen_group) or "").strip() or "(空)"
            groups[group] += 1
    return {
        "file": path.name,
        "rows": len(rows),
        "columns": columns,
        "sample_column": sample_column,
        "group_column": chosen_group,
        "groups": [{"name": name, "count": count} for name, count in sorted(groups.items())],
        "sample_ids": samples,
    }


def profile_input(input_path: str | Path, group_column: str = "") -> dict[str, Any]:
    """只读检查输入目录：表/样本文件、维度、分组与样本对齐。"""
    root = Path(input_path).expanduser()
    if not root.exists():
        raise ModalityError(f"输入目录不存在：{input_path}")
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        raise ModalityError(f"输入路径不是目录：{input_path}")
    top_files = sorted((path for path in root.iterdir() if path.is_file()), key=lambda p: p.name)
    names = {path.name.lower(): path for path in top_files}
    table_path = _find_named(names, TABLE_NAMES)
    obs_path = _find_named(names, OBSERVATION_NAMES)
    table = _profile_table(table_path) if table_path else None
    observations = _profile_observations(obs_path, group_column) if obs_path else None
    issues: list[str] = []
    warnings: list[str] = []
    matched = 0
    if table is None:
        issues.append("找不到特征表（需要 table.tsv 或 table.csv）")
    if observations is None:
        issues.append("找不到样本表（需要 observations.tsv 或 observations.csv）")
    if observations is not None:
        columns = observations.pop("columns")
        if group_column and group_column not in columns:
            issues.append(f"样本表没有分组列：{group_column}")
        if not observations.get("group_column"):
            issues.append("样本表找不到分组列")
        elif len(observations.get("groups") or []) < 2:
            issues.append("分组列少于 2 组，无法比较")
    table_samples = set(table.pop("sample_ids")) if table is not None else set()
    obs_samples = (
        set(observations.pop("sample_ids", [])) if observations is not None else set()
    )
    if table is not None and observations is not None:
        matched = len(table_samples & obs_samples)
        if matched == 0:
            issues.append("特征表与样本表没有对上的样本 ID")
        elif matched < len(table_samples) or matched < len(obs_samples):
            warnings.append(
                f"仅 {matched} 个样本对齐（特征表 {len(table_samples)}，样本表 {len(obs_samples)}）"
            )
    return {
        "input_path": str(root),
        "exists": True,
        "files": [
            {"name": path.name, "size": path.stat().st_size} for path in top_files[:100]
        ],
        "file_count": len(top_files),
        "table": table,
        "observations": observations,
        "matched_samples": matched,
        "ready": bool(table and observations and not issues),
        "issues": issues,
        "warnings": warnings,
        "suggested_modality": "microbiome_16s" if table and observations else "",
        "group_column": (observations or {}).get("group_column", group_column),
    }


def public_amplicon_dataset() -> dict[str, Any]:
    """指向本机 OmicsFlow 仓库自带的公开 16S 演示输入（只读）。"""
    repo = omicsflow_repo()
    path = repo / "benchmark_pack" / "amplicon_dietswap" / "inputs"
    available = (path / "table.tsv").is_file() and (path / "observations.tsv").is_file()
    return {
        "available": available,
        "path": str(path) if available else "",
        "label": "公开 16S 示例：dietswap（O'Keefe 2015）",
        "note": "OmicsFlow benchmark_pack 公开演示输入，只读，不随 Provenio 分发",
    }

def _structured_input_args(
    modality: str, input_p: Path, out_p: Path, group_column: str
) -> list[str] | None:
    """真实 CLI 表格类模态参数；输入目录含契约文件时启用。"""
    del out_p, group_column
    if not input_p.is_dir():
        return None
    names = {p.name.lower(): p for p in input_p.iterdir() if p.is_file()}
    if modality == "bulk_rnaseq":
        counts = (
            names.get("counts.tsv") or names.get("counts.csv") or names.get("counts_subset.tsv")
        )
        obs = names.get("observations.tsv") or names.get("samples.tsv")
        contrasts = names.get("contrasts.yaml") or names.get("contrasts.yml")
        if counts and obs and contrasts:
            return [
                "--counts",
                str(counts),
                "--observations",
                str(obs),
                "--contrasts",
                str(contrasts),
            ]
        return None
    if modality in {"microbiome_16s", "amplicon", "metabolomics"}:
        table = names.get("table.tsv") or names.get("table.csv")
        obs = names.get("observations.tsv") or names.get("samples.tsv")
        if table and obs:
            return ["--table", str(table), "--observations", str(obs)]
    return None


def build_args(
    modality: str,
    *,
    input_path: str,
    out_dir: str,
    group_column: str = "",
    name: str = "",
    extra_args: list[str] | None = None,
) -> list[str]:
    meta = next((m for m in MODALITIES if m["id"] == modality), None)
    if meta is None:
        raise ModalityError(f"未知组学模态：{modality}")
    explicit = _explicit_command(modality)
    if explicit:
        base = list(explicit)
    else:
        main_cmd = _main_command()
        if main_cmd:
            base = [*main_cmd, str(meta["subcommand"])]
        else:
            module = str(meta.get("module") or "")
            repo = omicsflow_repo()
            pkg = (
                _module_package_name(module)
                if module and (repo / "modules" / module).is_dir()
                else None
            )
            if not pkg:
                _, reason = resolve_command(modality)
                raise ModalityUnavailable(reason)
            base = ["python", "-m", pkg, "run"]
    structured = _structured_input_args(modality, Path(input_path), Path(out_dir), group_column)
    if structured is not None:
        args = [*base, *structured, "--out", str(out_dir)]
        if group_column:
            args += ["--group-column", str(group_column)]
        if extra_args:
            args += [str(a) for a in extra_args]
        return args
    args = [*base, "--input", str(input_path), "--out", str(out_dir)]
    if group_column:
        args += ["--group-column", str(group_column)]
    if name and modality in {"scrna", "spatial"}:
        args += ["--name", str(name)]
    if extra_args:
        args += [str(a) for a in extra_args]
    return args


def run_modality(
    modality: str,
    *,
    input_path: str | Path,
    out_dir: str | Path,
    group_column: str = "",
    name: str = "",
    extra_args: list[str] | None = None,
    timeout: int = 3600,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """运行一次模态分析并返回统一交付包描述（不修改参数、不编造结果）。"""
    input_p = Path(input_path).expanduser()
    if not input_p.exists():
        raise ModalityError(f"输入不存在：{input_p}")
    out_p = Path(out_dir).expanduser()
    if out_p.exists() and any(out_p.iterdir()):
        raise ModalityError(f"输出目录非空：{out_p}；请换一个空目录以免覆盖旧结果")
    args = build_args(
        modality,
        input_path=str(input_p),
        out_dir=str(out_p),
        group_column=group_column,
        name=name,
        extra_args=extra_args,
    )
    started = time.time()
    child_env = {**os.environ, **(env or {})}
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=int(timeout),
            env=child_env,
            cwd=str(omicsflow_repo()) if omicsflow_repo().is_dir() else None,
        )
    except subprocess.TimeoutExpired as exc:
        raise ModalityError(f"运行超时（{timeout} 秒）：{' '.join(args)}") from exc
    except FileNotFoundError as exc:
        raise ModalityUnavailable(f"命令不存在：{args[0]}") from exc
    duration_ms = int((time.time() - started) * 1000)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        tail = " / ".join(detail[-3:]) if detail else f"退出码 {proc.returncode}"
        raise ModalityError(f"OmicsFlow {modality} 失败（退出码 {proc.returncode}）：{tail}")
    if not out_p.is_dir():
        raise ModalityError(f"OmicsFlow {modality} 没有写出输出目录：{out_p}")
    try:
        package = inspect_package(out_p)
    except DeliveryContractError as exc:
        raise ModalityError(str(exc)) from exc
    if not package.get("figures"):
        pngs = sorted(p for p in out_p.rglob("*.png") if p.is_file())
        if pngs:
            package["figures"] = [
                {
                    "id": f"out-{idx}",
                    "file_png": str(png),
                    "title": png.stem,
                    "caption_zh": "",
                    "how_to_read_zh": "",
                }
                for idx, png in enumerate(pngs)
            ]
            package["figure_count"] = len(pngs)
    if not package.get("levels"):
        outputs = [p for p in out_p.rglob("*") if p.is_file()]
        if outputs:
            package["levels"] = [
                {
                    "id": "outputs",
                    "name": "OmicsFlow 输出",
                    "label": "OmicsFlow 输出",
                    "dir": ".",
                    "files": len(outputs),
                    "bytes": sum(p.stat().st_size for p in outputs),
                }
            ]
            package["output_files"] = sorted(
                p.relative_to(out_p).as_posix() for p in outputs
            )[:200]
    package["duration_ms"] = duration_ms
    package["command"] = " ".join(args)
    package["stdout_tail"] = (proc.stdout or "").strip().splitlines()[-5:]
    return package
