"""只读目录扫描器：分类、A4 指纹、结果类文件全量 SHA-256、增量更新与离线卷保护。"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from provenio.registry.assets_index import asset_bigram_text, asset_name, index_asset
from provenio.registry.ignore import IgnoreRules
from provenio.registry.volumes import register_scan_root

FULL_HASH_KINDS = {"script", "table", "figure", "doc", "report"}
FORBIDDEN_CONTENT_SEGMENTS = ("01_原始数据入口",)
CHUNK_SIZE = 1024 * 1024

SCRIPT_EXT = {".py", ".r", ".sh", ".bash", ".zsh", ".rmd", ".qmd", ".ipynb", ".pl"}
TABLE_EXT = {".csv", ".tsv", ".xlsx", ".xls", ".parquet", ".feather"}
FIGURE_EXT = {".png", ".jpg", ".jpeg", ".svg", ".eps", ".tif", ".tiff", ".webp", ".gif"}
DOC_EXT = {".md", ".txt", ".rst", ".doc", ".docx", ".ppt", ".pptx", ".tex"}
REPORT_EXT = {".html", ".htm", ".pdf"}
RAW_SUFFIXES = (
    ".fastq.gz",
    ".fq.gz",
    ".vcf.gz",
    ".csv.gz",
    ".tsv.gz",
    ".fastq",
    ".fq",
    ".bam",
    ".sam",
    ".vcf",
    ".h5",
    ".h5ad",
    ".hdf5",
    ".mtx",
    ".rds",
    ".rdata",
    ".loom",
    ".npy",
    ".npz",
    ".raw",
    ".zip",
    ".tar.gz",
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class ScanStats:
    root: str
    offline: bool = False
    total_files: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    removed: int = 0
    ignored: int = 0
    skipped_symlinks: int = 0
    content_forbidden_files: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def classify(rel_path: str) -> str:
    """按扩展名分类：script/table/figure/doc/report/raw/other。"""
    name = rel_path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in RAW_SUFFIXES:
        if name.endswith(suffix):
            return "raw"
    suffix = Path(name).suffix
    if suffix in SCRIPT_EXT:
        return "script"
    if suffix in TABLE_EXT:
        return "table"
    if suffix in FIGURE_EXT:
        return "figure"
    if suffix in DOC_EXT:
        return "doc"
    if suffix in REPORT_EXT:
        return "report"
    return "other"


def _content_forbidden(rel_path: str, segments: tuple[str, ...]) -> bool:
    if not segments:
        return False
    return any(part in segments for part in rel_path.split("/"))


def fingerprint_file(path: Path, size: int, mtime_ns: int) -> str:
    """A4 指纹：大小 + mtime_ns + 首尾各 1 MB 的 SHA-256（小文件读取全部）。"""
    h = hashlib.sha256()
    h.update(f"{size}|{mtime_ns}|".encode())
    with path.open("rb") as fh:
        if size <= 2 * CHUNK_SIZE:
            h.update(fh.read())
        else:
            h.update(fh.read(CHUNK_SIZE))
            fh.seek(size - CHUNK_SIZE)
            h.update(fh.read(CHUNK_SIZE))
    return "a4:" + h.hexdigest()


def meta_fingerprint(size: int, mtime_ns: int) -> str:
    """禁止读取内容的路径只用元数据生成指纹。"""
    h = hashlib.sha256(f"meta|{size}|{mtime_ns}".encode())
    return "meta:" + h.hexdigest()


def full_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(CHUNK_SIZE)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def ensure_project(conn: sqlite3.Connection, name: str, root_path: str | None = None) -> int:
    row = conn.execute("SELECT id FROM projects WHERE name=?", (name,)).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO projects(name, root_path, created_at) VALUES (?, ?, ?)",
        (name, root_path, _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def _iter_entries(root: Path, rules: IgnoreRules):
    """只读遍历目录（不跟随符号链接），产出 (path, rel, is_dir, stat_info)。"""
    stack: list[tuple[Path, str]] = [(root, "")]
    while stack:
        directory, rel_dir = stack.pop()
        try:
            entries = sorted(os.scandir(directory), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            try:
                if entry.is_symlink():
                    yield Path(entry.path), rel, False, "symlink", None
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if rules.is_ignored(rel, is_dir=True):
                        yield None, rel, True, "ignored", None
                        continue
                    stack.append((Path(entry.path), rel))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if rules.is_ignored(rel, is_dir=False):
                    yield None, rel, False, "ignored", None
                    continue
                yield Path(entry.path), rel, False, "file", entry.stat(follow_symlinks=False)
            except OSError:
                continue


def scan_root(
    conn: sqlite3.Connection,
    root_path: str | Path,
    project_name: str | None = None,
    project_id: int | None = None,
    ignore_globs: list[str] | None = None,
    volume_uuid: str | None = None,
    mount_hint: str | None = None,
    forbidden_content_segments: tuple[str, ...] = FORBIDDEN_CONTENT_SEGMENTS,
) -> ScanStats:
    """扫描一个根目录，增量更新档案库；对根目录只读。"""
    root = Path(root_path).expanduser().resolve(strict=False)
    stats = ScanStats(root=str(root))
    # 扫描根本身属于禁止读内容的目录（例如把外置卷的"01_原始数据入口"作为显式扫描根），
    # 其下所有文件同样只用元数据指纹，不读取内容。
    root_is_forbidden = root.name in set(forbidden_content_segments)

    if project_id is None:
        if not project_name:
            project_name = root.name or "default"
        project_id = ensure_project(conn, project_name, str(root))
    scan_root_id = register_scan_root(
        conn,
        project_id,
        root,
        ignore_globs=ignore_globs,
        volume_uuid=volume_uuid,
        mount_hint=mount_hint,
        online=root.exists() and root.is_dir(),
    )
    if not (root.exists() and root.is_dir()):
        conn.execute("UPDATE scan_roots SET online=0 WHERE id=?", (scan_root_id,))
        conn.commit()
        stats.offline = True
        # 卷未挂载：不删除该卷下的历史资产（exists_flag 保持原值），只标记离线。
        return stats

    conn.execute("UPDATE scan_roots SET online=1 WHERE id=?", (scan_root_id,))
    rules = IgnoreRules.from_root(root, defaults=True)
    for pattern in ignore_globs or []:
        rules.add_pattern(pattern)

    existing_rows = conn.execute(
        "SELECT id, path, size, mtime_ns, exists_flag FROM assets WHERE project_id=?",
        (project_id,),
    ).fetchall()
    existing = {row["path"]: row for row in existing_rows}
    seen_paths: set[str] = set()
    now = _now()
    root_prefix = str(root).rstrip(os.sep) + os.sep

    for path, rel, _is_dir, status, st in _iter_entries(root, rules):
        if status == "ignored":
            stats.ignored += 1
            continue
        if status == "symlink":
            stats.skipped_symlinks += 1
            continue
        if status != "file" or st is None:
            continue
        stats.total_files += 1
        abs_path = str(path)
        seen_paths.add(abs_path)
        prev = existing.get(abs_path)
        if (
            prev is not None
            and prev["exists_flag"]
            and int(prev["size"]) == st.st_size
            and int(prev["mtime_ns"]) == st.st_mtime_ns
        ):
            stats.unchanged += 1
            continue
        kind = classify(rel)
        forbidden = root_is_forbidden or _content_forbidden(rel, forbidden_content_segments)
        try:
            if forbidden:
                fingerprint = meta_fingerprint(st.st_size, st.st_mtime_ns)
                sha = None
                stats.content_forbidden_files += 1
            else:
                fingerprint = fingerprint_file(path, st.st_size, st.st_mtime_ns)
                sha = full_sha256(path) if kind in FULL_HASH_KINDS else None
        except OSError:
            continue
        if prev is None:
            cur = conn.execute(
                "INSERT INTO assets(project_id, path, rel_path, kind, size, mtime, mtime_ns, "
                "fingerprint, sha256, first_seen, last_seen, exists_flag, name, bigram_text) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (
                    project_id,
                    abs_path,
                    rel,
                    kind,
                    st.st_size,
                    float(st.st_mtime),
                    st.st_mtime_ns,
                    fingerprint,
                    sha,
                    now,
                    now,
                    asset_name(rel),
                    asset_bigram_text(rel),
                ),
            )
            index_asset(conn, asset_id=int(cur.lastrowid), rel_path=rel)
            stats.new += 1
        else:
            conn.execute(
                "UPDATE assets SET rel_path=?, kind=?, size=?, mtime=?, mtime_ns=?, "
                "fingerprint=?, sha256=?, last_seen=?, exists_flag=1, name=?, bigram_text=? "
                "WHERE id=?",
                (
                    rel,
                    kind,
                    st.st_size,
                    float(st.st_mtime),
                    st.st_mtime_ns,
                    fingerprint,
                    sha,
                    now,
                    asset_name(rel),
                    asset_bigram_text(rel),
                    prev["id"],
                ),
            )
            index_asset(conn, asset_id=int(prev["id"]), rel_path=rel)
            stats.changed += 1

    for abs_path, row in existing.items():
        if not abs_path.startswith(root_prefix) or abs_path in seen_paths:
            continue
        if row["exists_flag"]:
            conn.execute(
                "UPDATE assets SET exists_flag=0, last_seen=? WHERE id=?",
                (now, row["id"]),
            )
            stats.removed += 1
    conn.execute("UPDATE scan_roots SET last_scan_at=? WHERE id=?", (now, scan_root_id))
    conn.commit()
    return stats
