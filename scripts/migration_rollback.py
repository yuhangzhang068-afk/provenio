#!/usr/bin/env python3
"""迁移前热备份 + 版本记录，用于迁移回滚演练（回滚本体用 backup_restore.py --restore）。"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup_restore import make_backup  # noqa: E402


def current_versions(db: Path) -> list[int]:
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        return [int(r[0]) for r in rows]
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/backups"))
    parser.add_argument("--label", default="pre-migrate")
    args = parser.parse_args()
    manifest = make_backup(args.db, args.out, args.label)
    manifest["schema_versions"] = current_versions(args.db)
    (args.out / f"{Path(manifest['file']).stem}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
