#!/usr/bin/env python3
"""文件行数门禁：软上限 500 行、硬上限 800 行（生成文件除外）。

用法：
    python scripts/check_filesize.py [--root PATH] [--soft 500] [--hard 800]

退出码：存在超过硬上限的文件时为 1，否则为 0（超过软上限只打印警告）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_SOFT = 500
DEFAULT_HARD = 800

# 生成文件白名单：路径任一段匹配 model-catalog / model_catalog / modelcatalog。
WHITELIST_PATTERNS = ("model-catalog", "model_catalog", "modelcatalog")

# 文件前几行含这些标记时视为生成文件。
GENERATED_MARKERS = ("@generated", "code generated", "auto-generated", "do not edit")

CHECK_EXTENSIONS = {
    ".py",
    ".r",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".css",
    ".scss",
    ".html",
    ".htm",
    ".sql",
    ".sh",
    ".bash",
    ".zsh",
}

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    ".rlib",
    ".cache",
    ".studio",
    ".pytest_cache",
    ".ruff_cache",
    ".import_linter_cache",
    ".mypy_cache",
    "node_modules",
    "__pycache__",
    "third_party",
    "build",
    "dist",
    "htmlcov",
}


def is_whitelisted(rel_path: Path, text: str) -> bool:
    """生成文件白名单：model-catalog 类路径，或文件头声明为自动生成。"""
    lowered_parts = [part.lower() for part in rel_path.parts]
    if any(pattern in part for part in lowered_parts for pattern in WHITELIST_PATTERNS):
        return True
    # 第三方自托管字体的 CSS（@fontsource 生成，随 OFL 许可证原样分发）
    if rel_path.as_posix().startswith("docs/design/fonts/"):
        return True
    head = "\n".join(text.splitlines()[:5]).lower()
    return any(marker in head for marker in GENERATED_MARKERS)


def count_lines(text: str) -> int:
    return len(text.splitlines())


def iter_source_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root)
        if any(part in EXCLUDED_DIRS or part.endswith(".egg-info") for part in rel.parts):
            continue
        if path.suffix.lower() not in CHECK_EXTENSIONS:
            continue
        yield path, rel


def check(
    root: Path, soft: int, hard: int
) -> tuple[list[tuple[Path, int]], list[tuple[Path, int]], int, int]:
    """返回 (软超限列表, 硬超限列表, 检查文件数, 白名单跳过数)。"""
    soft_hits: list[tuple[Path, int]] = []
    hard_hits: list[tuple[Path, int]] = []
    checked = 0
    skipped = 0
    for path, rel in iter_source_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = path.read_text(encoding="utf-8", errors="replace")
        if is_whitelisted(rel, text):
            skipped += 1
            continue
        checked += 1
        lines = count_lines(text)
        if lines > hard:
            hard_hits.append((rel, lines))
        elif lines > soft:
            soft_hits.append((rel, lines))
    return soft_hits, hard_hits, checked, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查源码文件行数是否超过软/硬上限。")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--soft", type=int, default=DEFAULT_SOFT)
    parser.add_argument("--hard", type=int, default=DEFAULT_HARD)
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if not root.is_dir():
        print(f"根目录不存在：{root}", file=sys.stderr)
        return 2

    soft_hits, hard_hits, checked, skipped = check(root, args.soft, args.hard)
    print(
        f"文件行数检查：软上限 {args.soft}，硬上限 {args.hard}"
        f"（生成文件白名单跳过 {skipped} 个）"
    )
    for rel, lines in soft_hits:
        print(f"[SOFT] {rel}: {lines} 行（超过软上限，未超过硬上限）")
    for rel, lines in hard_hits:
        print(f"[FAIL] {rel}: {lines} 行（超过硬上限）")
    print(f"检查 {checked} 个文件：{len(hard_hits)} 个超过硬上限，{len(soft_hits)} 个超过软上限。")
    return 1 if hard_hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
