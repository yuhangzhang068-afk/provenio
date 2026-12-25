#!/usr/bin/env python3
"""Provenio 备份与恢复演练脚本：SQLite 在线备份、SHA-256 校验、完整性检查与安全恢复。

用法：
  python scripts/backup_restore.py --db data/demo.db --out data/backups --label drill
  python scripts/backup_restore.py --restore data/backups/provenio-....db --db /tmp/restored.db
恢复时先校验同目录 .json 清单（如有）的 SHA-256，再用 sqlite backup API 写入目标，校验 integrity_check。
"""

# ruff: noqa: E501

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_backup(db: Path, out_dir: Path, label: str) -> dict:
    if not db.is_file():
        raise SystemExit(f"档案库不存在：{db}")
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch for ch in label if ch.isalnum() or ch in "-_")[:32] or "manual"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = out_dir / f"provenio-{stamp}-{safe}.db"
    src = sqlite3.connect(str(db))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    manifest = {
        "schema": "provenio.backup/1",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": str(db),
        "file": target.name,
        "sha256": sha256_file(target),
        "size_bytes": target.stat().st_size,
    }
    (out_dir / f"{target.stem}.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def restore_backup(backup: Path, target: Path) -> dict:
    if not backup.is_file():
        raise SystemExit(f"备份不存在：{backup}")
    manifest_path = backup.with_suffix(".json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else None
    actual = sha256_file(backup)
    if manifest and manifest.get("sha256") != actual:
        raise SystemExit("SHA-256 校验失败：备份文件与清单不一致，拒绝恢复")
    try:
        source = sqlite3.connect(str(backup))
        try:
            check = source.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise SystemExit(f"备份完整性检查失败：{check}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.unlink()
            dest = sqlite3.connect(str(target))
            try:
                source.backup(dest)
                dest_check = dest.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                dest.close()
        finally:
            source.close()
    except sqlite3.DatabaseError as exc:
        raise SystemExit(f"备份文件不是可用的 SQLite 数据库，拒绝恢复：{exc}") from exc
    if dest_check != "ok":
        raise SystemExit(f"恢复后完整性检查失败：{dest_check}")
    return {"restored_to": str(target), "sha256_verified": manifest is not None, "integrity": dest_check}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="备份源或恢复目标档案库")
    parser.add_argument("--out", type=Path, default=Path("data/backups"), help="备份输出目录")
    parser.add_argument("--label", default="manual")
    parser.add_argument("--restore", type=Path, help="要恢复的备份文件")
    args = parser.parse_args(argv)
    if args.restore:
        result = restore_backup(args.restore, args.db)
    else:
        result = make_backup(args.db, args.out, args.label)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
