"""目录零写入快照：记录每个条目的相对路径、类型、大小与 mtime_ns，只读元数据。"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path


def snapshot_tree(root: str | Path) -> dict[str, dict]:
    root_path = Path(root)
    snapshot: dict[str, dict] = {}
    if not root_path.exists():
        return snapshot
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for name in [*dirnames, *filenames]:
            path = Path(dirpath) / name
            rel = path.relative_to(root_path).as_posix()
            try:
                st = path.lstat()
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                entry_type = "link"
            elif stat.S_ISDIR(st.st_mode):
                entry_type = "dir"
            else:
                entry_type = "file"
            snapshot[rel] = {
                "type": entry_type,
                "size": int(st.st_size),
                "mtime_ns": int(st.st_mtime_ns),
            }
    return snapshot


def diff_snapshots(before: dict[str, dict], after: dict[str, dict]) -> dict[str, list[str]]:
    before_keys = set(before)
    after_keys = set(after)
    added = sorted(after_keys - before_keys)
    removed = sorted(before_keys - after_keys)
    changed = sorted(
        key for key in (before_keys & after_keys) if before[key] != after[key]
    )
    return {"added": added, "removed": removed, "changed": changed}


def save_snapshot(snapshot: dict[str, dict], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snapshot, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return target


def load_snapshot(path: str | Path) -> dict[str, dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
