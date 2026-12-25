"""OmicsFlow 交付包读取适配（R1）：兼容新旧编号目录、delivery.json 与 figures_manifest.json。

新骨架示例：`02.QC/ … 98.SupFile/ 99.Report/`；旧骨架：`0.SupFile/ … 6.Report/`。
本模块只读交付包里的清单与图片元数据，不生成分析结论。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class DeliveryContractError(ValueError):
    """交付包无法解析（中文消息直接展示给作者）。"""


LEVEL_CANONICAL: dict[str, str] = {
    "sup": "sup",
    "qc": "qc",
    "mapping": "mapping",
    "quant": "quant",
    "differential": "differential",
    "enrichment": "enrichment",
    "report": "report",
}

LEVEL_LABELS = {
    "sup": "补充文件",
    "qc": "质控",
    "mapping": "比对",
    "quant": "定量",
    "differential": "差异分析",
    "enrichment": "富集",
    "report": "报告",
}


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def canonical_level(name: str) -> str | None:
    """把 `02.QC` / `4.Differential` / `0.SupFile` 统一成短名。"""
    lowered = name.strip().lower()
    for token, canonical in LEVEL_CANONICAL.items():
        if token in lowered:
            return canonical
    return None


def _dir_for_level(name: str) -> str | None:
    """从 delivery.json 的层级名恢复目录名（`02.QC`、`4.Differential`）。"""
    stripped = name.strip()
    if not stripped:
        return None
    if stripped[0].isdigit():
        return stripped
    canonical = canonical_level(stripped)
    if canonical == "sup":
        return "0.SupFile"
    if canonical == "qc":
        return "1.QC"
    if canonical == "mapping":
        return "2.Mapping"
    if canonical == "quant":
        return "3.Quant"
    if canonical == "differential":
        return "4.Differential"
    if canonical == "enrichment":
        return "5.Enrichment"
    if canonical == "report":
        return "6.Report"
    return stripped


def _find_level_dirs(package: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for child in sorted(package.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        canonical = canonical_level(child.name)
        if canonical and canonical not in found:
            found[canonical] = child
    return found


def _find_figure_manifests(package: Path) -> list[Path]:
    package = package.resolve()
    preferred: list[Path] = []
    for rel in ("figures/figures_manifest.json", "figures_manifest.json"):
        path = package / rel
        if path.is_file():
            preferred.append(path)
    for path in sorted(package.rglob("figures_manifest.json")):
        resolved = path.resolve()
        if resolved in preferred:
            continue
        rel_parts = path.relative_to(package).parts
        if any(
            part.startswith(".") or part in {"__pycache__", "node_modules"}
            for part in rel_parts
        ):
            continue
        preferred.append(resolved)
    return preferred


def read_figures(package_dir: str | Path) -> list[dict[str, Any]]:
    """读取所有 figures_manifest.json，解析图片绝对路径并去重。"""
    package = Path(package_dir).resolve()
    figures: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for manifest_path in _find_figure_manifests(package):
        raw = _load_json(manifest_path)
        entries: list[Any] = []
        if isinstance(raw, list):
            entries = raw
        elif isinstance(raw, dict):
            value = raw.get("figures")
            if isinstance(value, list):
                entries = value
        if not entries:
            continue
        base = manifest_path.parent
        section = package.name if base == package else base.relative_to(package).as_posix()
        for index, item in enumerate(entries, start=1):
            if not isinstance(item, dict):
                continue
            png = str(item.get("file_png") or "")
            pdf = str(item.get("file_pdf") or "")
            png_path = (base / png) if png else None
            if png_path is not None and not png_path.is_file():
                alt = package / png
                png_path = alt if alt.is_file() else png_path
            pdf_path = (base / pdf) if pdf else None
            if pdf_path is not None and not pdf_path.is_file():
                alt = package / pdf
                pdf_path = alt if alt.is_file() else pdf_path
            key = str(png_path.resolve()) if png_path is not None else f"{manifest_path}:{index}"
            entry = {
                "id": str(item.get("id") or f"fig_{index:02d}"),
                "title": str(item.get("title") or item.get("id") or f"图 {index}"),
                "caption_zh": str(item.get("caption_zh") or ""),
                "how_to_read_zh": str(item.get("how_to_read_zh") or ""),
                "file_png": str(png_path) if png_path is not None else "",
                "file_pdf": str(pdf_path) if pdf_path is not None else "",
                "png_rel": (
                    png_path.relative_to(package).as_posix()
                    if png_path is not None and png_path.is_relative_to(package)
                    else png
                ),
                "pdf_rel": (
                    pdf_path.relative_to(package).as_posix()
                    if pdf_path is not None and pdf_path.is_relative_to(package)
                    else pdf
                ),
                "png_exists": bool(png_path is not None and png_path.is_file()),
                "n": item.get("n"),
                "test": item.get("test"),
                "section": section,
            }
            if key in seen:
                old_index = seen[key]
                old = figures[old_index]
                old_score = (
                    len(old.get("caption_zh") or "") + len(old.get("how_to_read_zh") or ""),
                    old.get("png_exists"),
                )
                new_score = (
                    len(entry.get("caption_zh") or "") + len(entry.get("how_to_read_zh") or ""),
                    entry.get("png_exists"),
                )
                if new_score >= old_score:
                    figures[old_index] = entry
                continue
            seen[key] = len(figures)
            figures.append(entry)
    return figures


def guess_modality(package: Path, delivery: dict[str, Any] | None = None) -> str:
    module_card = _load_json(package / "module_card.json") or {}
    haystack = " ".join(
        [
            package.name,
            str(module_card.get("id") or ""),
            str(module_card.get("modality") or ""),
            str((delivery or {}).get("modality") or ""),
            str((delivery or {}).get("project") or ""),
            " ".join(str(p.name) for p in package.iterdir() if p.is_dir()),
            " ".join(str(item.get("id") or "") for item in read_figures(package)[:20]),
        ]
    ).lower()
    if "spatial" in haystack or "visium" in haystack or "空间" in haystack:
        return "spatial"
    if (
        "scrna" in haystack
        or "single_cell" in haystack
        or "single-cell" in haystack
        or "单细胞" in haystack
    ):
        return "scrna"
    if "16s" in haystack or "amplicon" in haystack:
        return "microbiome_16s"
    if "metabol" in haystack or "代谢" in haystack:
        return "metabolomics"
    return "bulk_rnaseq"


def inspect_package(package_dir: str | Path) -> dict[str, Any]:
    """读取 OmicsFlow（含新模块）交付包，返回统一结构。"""
    package = Path(package_dir).expanduser().resolve()
    if not package.is_dir():
        raise DeliveryContractError(f"交付目录不存在：{package}")
    delivery = _load_json(package / "delivery.json")
    if delivery is not None and not isinstance(delivery, dict):
        delivery = None
    disk_levels = _find_level_dirs(package)

    levels: list[dict[str, Any]] = []
    seen_canonical: set[str] = set()
    if isinstance(delivery, dict) and isinstance(delivery.get("levels"), dict):
        for raw_name, info in delivery["levels"].items():
            canonical = canonical_level(str(raw_name)) or str(raw_name).lower()
            dirname = _dir_for_level(str(raw_name))
            folder = disk_levels.get(canonical) or (package / dirname if dirname else None)
            files = info.get("files") if isinstance(info, dict) else None
            count = len(files) if isinstance(files, list) else 0
            total_bytes = (
                sum(int(f.get("bytes") or 0) for f in files if isinstance(f, dict))
                if isinstance(files, list)
                else 0
            )
            if folder is not None and folder.is_dir() and not count:
                entries = [p for p in folder.rglob("*") if p.is_file()]
                count = len(entries)
                total_bytes = sum(p.stat().st_size for p in entries)
            levels.append(
                {
                    "name": str(raw_name),
                    "canonical": canonical,
                    "label": LEVEL_LABELS.get(canonical, str(raw_name)),
                    "dir": folder.name if folder is not None else dirname,
                    "dir_exists": bool(folder is not None and folder.is_dir()),
                    "files": count,
                    "bytes": total_bytes,
                    "contrasts": (info.get("contrasts") if isinstance(info, dict) else None) or [],
                }
            )
            seen_canonical.add(canonical)
    for canonical, folder in disk_levels.items():
        if canonical in seen_canonical:
            continue
        entries = [p for p in folder.rglob("*") if p.is_file()]
        levels.append(
            {
                "name": folder.name,
                "canonical": canonical,
                "label": LEVEL_LABELS.get(canonical, folder.name),
                "dir": folder.name,
                "dir_exists": True,
                "files": len(entries),
                "bytes": sum(p.stat().st_size for p in entries),
                "contrasts": [],
            }
        )
    levels.sort(
        key=lambda item: (
            list(LEVEL_LABELS).index(item["canonical"])
            if item["canonical"] in LEVEL_LABELS
            else 99,
            item["name"],
        )
    )

    figures = read_figures(package)
    validation = _load_json(package / "validation_report.json")
    module_card = _load_json(package / "module_card.json")
    if not isinstance(module_card, dict):
        module_card = None
    summary = _load_json(package / "summary.json")
    if not isinstance(summary, dict):
        summary = None
    manifest = _load_json(package / "run_manifest.json")
    if not isinstance(manifest, dict):
        manifest = None
    report_html = package / "report.html"
    if not report_html.is_file():
        for candidate in ("99.Report/report.html", "6.Report/report.html"):
            if (package / candidate).is_file():
                report_html = package / candidate
                break
    contrasts: list[dict[str, Any]] = []
    for level in levels:
        for item in level.get("contrasts") or []:
            if isinstance(item, dict) and item.get("id"):
                contrasts.append({"id": str(item["id"]), "level": level["canonical"], **item})
    return {
        "package_dir": str(package),
        "project": (delivery or {}).get("project") or (module_card or {}).get("id") or package.name,
        "delivery_present": delivery is not None,
        "delivery_version": (delivery or {}).get("omicsflow_version")
        or (manifest or {}).get("tool_version")
        or "",
        "levels": levels,
        "figures": figures,
        "figure_count": len(figures),
        "contrasts": contrasts,
        "modality": guess_modality(package, delivery),
        "module_card": module_card,
        "validation": validation if isinstance(validation, dict) else None,
        "summary": summary,
        "run_manifest": manifest,
        "report_path": str(report_html) if report_html.is_file() else "",
        "new_skeleton": any(
            level["name"].startswith(
                ("01", "02", "03", "04", "05", "06", "07", "08", "09", "98", "99")
            )
            for level in levels
        ),
    }
