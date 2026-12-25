"""仓库卫生检查：禁止误生成文件与临时垃圾进入仓库。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAD_PREFIXES = ("<sqlite3.Connection object at ",)
SKIP_DIRS = {".git", ".venv", ".cache", ".pytest_cache", ".ruff_cache", ".rlib", "node_modules"}


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout.decode("utf-8", "replace")
        return [p for p in out.split("\0") if p]
    except Exception:
        return []


def main() -> int:
    bad: list[str] = []
    for path in ROOT.iterdir():
        if path.name.startswith(BAD_PREFIXES):
            bad.append(path.name)
    for rel in _tracked_files():
        if Path(rel).name.startswith(BAD_PREFIXES):
            bad.append(rel)
    if bad:
        print("仓库卫生检查失败：发现误生成的 sqlite 文件：")
        for item in bad:
            print(f"  - {item}")
        return 1
    print("仓库卫生检查通过：0 个误生成文件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
