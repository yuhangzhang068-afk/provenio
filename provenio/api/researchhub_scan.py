# ruff: noqa: E501
"""个人研究数据台账：只读扫描目录树（不改动、不复制任何文件内容）。"""

from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
from typing import Any

DEFAULT_HASH_LIMIT_BYTES = 20 * 1024 * 1024

SKIP_DIRS = {
    ".git",
    ".svn",
    ".hg",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    # 随项目带的依赖包，不是研究资料
    "R_library",
    "renv",
    "site-packages",
}
SKIP_FILES = {".DS_Store", "Thumbs.db"}

SCRIPT_EXTS = {
    ".py", ".r", ".sh", ".m", ".ipynb", ".jl", ".do", ".bat", ".ps1", ".rmd", ".mjs",
    ".c", ".cpp", ".h", ".hpp",
}  # fmt: skip
DATA_OBJECT_EXTS = {".rds", ".rda", ".rdata", ".pkl", ".npy", ".npz", ".h5", ".h5ad"}
SLIDE_EXTS = {".ppt", ".pptx", ".key"}
DOC_EXTS = {".md", ".docx", ".doc", ".txt", ".tex", ".rtf"}
TABLE_EXTS = {".csv", ".tsv", ".xlsx", ".xls", ".parquet", ".json", ".yaml", ".yml"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".svg", ".eps", ".gif"}
PDF_EXT = ".pdf"

TASK_PATTERNS = [
    re.compile(r"(?i)(?<![A-Za-z0-9])[Nn]-\d{1,4}(?![0-9])"),
    re.compile(r"第\s*(\d{1,3})\s*批"),
    re.compile(r"批次?[-_ ]?(\d{1,3})"),
]
DATE_RE = re.compile(r"(20\d{2})[-_.年]?(\d{2})[-_.月]?(\d{2})")


def _norm_task(raw: str) -> str:
    text = raw.strip()
    if re.fullmatch(r"(?i)n-\d+", text):
        return text.upper()
    return text.replace(" ", "")


def extract_task_no(rel_path: str) -> str:
    for pattern in TASK_PATTERNS:
        match = pattern.search(rel_path)
        if not match:
            continue
        if match.lastindex:
            prefix = "批次" if "批" in match.group(0) else "N-"
            return f"{prefix}{match.group(1)}"
        return _norm_task(match.group(0))
    return ""


def extract_file_date(rel_path: str) -> str:
    for match in DATE_RE.finditer(rel_path):
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        if month == 2 and day > 29:
            continue
        if month in (4, 6, 9, 11) and day > 30:
            continue
        return f"{year:04d}-{month:02d}-{day:02d}"
    return ""


def classify(rel_path: str, ext: str) -> str:
    """按目录关键词与扩展名归入 10 类（顺序：脚本→稿件→文献→笔记→图/分析结果→原始→处理后→表→其他）。"""
    low = rel_path.lower()
    dirs = low.rsplit("/", 1)[0] if "/" in low else low
    ext_low = ext.lower()
    if ext_low in SCRIPT_EXTS or any(k in dirs for k in ("脚本", "代码", "script", "scripts", "/code/", "src/")):
        return "脚本"
    if ext_low in SLIDE_EXTS:
        return "稿件"
    if any(k in low for k in ("稿件", "手稿", "初稿", "终稿", "论文版本", "manuscript", "draft", "正文", "章节")):
        if ext_low in DOC_EXTS or ext_low == PDF_EXT:
            return "稿件"
    if any(k in low for k in ("文献", "参考文献", "reference", "literature", "/lit/", "papers")):
        return "文献"
    if ext_low in DOC_EXTS and any(k in low for k in ("笔记", "问答", "备忘", "notes", "/qa/", "sop", "方案", "protocol")):
        return "笔记与问答"
    if any(k in dirs for k in ("分析结果", "analysis_results", "/results", "outputs", "/output", "运行结果")):
        return "分析结果"
    if ext_low in IMAGE_EXTS or any(k in dirs for k in ("图件", "图集", "图片", "/图", "figures", "figure", "/plots", "/plot")):
        if ext_low != PDF_EXT:
            return "图"
    if any(k in dirs for k in ("原始", "raw", "源数据")):
        return "原始数据"
    if ext_low in DATA_OBJECT_EXTS or any(
        k in dirs for k in ("处理后", "处理", "processed", "clean", "derived")
    ):
        return "处理后"
    if ext_low in TABLE_EXTS:
        return "表"
    return "其他"


def _sha256(path: Path, limit: int) -> tuple[str | None, str]:
    try:
        size = path.stat().st_size
    except OSError:
        return None, "stat_failed"
    if size > limit:
        return None, "skipped_large"
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None, "read_failed"
    return digest.hexdigest(), "hashed"


def scan_tree(root: str | Path, *, hash_limit_bytes: int = DEFAULT_HASH_LIMIT_BYTES) -> dict[str, Any]:
    """只读遍历 root：记录路径/大小/修改时间、任务号、日期与 SHA-256（超大文件跳过哈希）。"""
    started = time.monotonic()
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise FileNotFoundError(f"目录不存在：{root_path}")
    files: list[dict[str, Any]] = []
    skipped_dirs = 0
    skipped_symlinks = 0
    skipped_files = 0
    total_bytes = 0
    inodes: set[tuple[int, int]] = set()
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        kept: list[str] = []
        for name in sorted(dirnames):
            full = Path(dirpath) / name
            if name in SKIP_DIRS or name.startswith(".") or full.is_symlink():
                skipped_dirs += 1
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            if name in SKIP_FILES or name.startswith("."):
                skipped_files += 1
                continue
            full = Path(dirpath) / name
            try:
                info = full.lstat()
            except OSError:
                skipped_files += 1
                continue
            if full.is_symlink():
                skipped_symlinks += 1
                continue
            if not full.is_file():
                skipped_files += 1
                continue
            rel_path = full.relative_to(root_path).as_posix()
            ext = full.suffix.lower()
            # 硬链接是同一个文件，不占两份，不参与重复判定
            if info.st_nlink > 1 and (info.st_dev, info.st_ino) in inodes:
                digest, status = None, "hardlink"
            else:
                inodes.add((info.st_dev, info.st_ino))
                digest, status = _sha256(full, hash_limit_bytes)
            total_bytes += int(info.st_size)
            files.append(
                {
                    "rel_path": rel_path,
                    "abs_path": str(full),
                    "name": name,
                    "category": classify(rel_path, ext),
                    "ext": ext,
                    "size_bytes": int(info.st_size),
                    "mtime": float(info.st_mtime),
                    "sha256": digest,
                    "hash_status": status,
                    "task_no": extract_task_no(rel_path),
                    "file_date": extract_file_date(rel_path),
                    "parent_dir": rel_path.rsplit("/", 1)[0] if "/" in rel_path else "",
                }
            )
    duration_ms = int((time.monotonic() - started) * 1000)
    return {
        "root_path": str(root_path),
        "duration_ms": duration_ms,
        "hash_limit_bytes": int(hash_limit_bytes),
        "files": files,
        "stats": {
            "files_total": len(files),
            "total_bytes": total_bytes,
            "hashed": sum(1 for item in files if item["hash_status"] == "hashed"),
            "skipped_large": sum(1 for item in files if item["hash_status"] == "skipped_large"),
            "skipped_other": sum(
                1 for item in files if item["hash_status"] not in ("hashed", "skipped_large")
            ),
            "skipped_dirs": skipped_dirs,
            "skipped_symlinks": skipped_symlinks,
            "skipped_files": skipped_files,
        },
    }
