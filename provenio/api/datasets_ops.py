"""PW-W1 数据工作台编排：上传登记、画像、编辑新版本与元数据。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from pathlib import Path
from typing import Any

from provenio.adapters import tabular
from provenio.registry import datasets as repo

MAX_UPLOAD_MB = tabular.MAX_UPLOAD_BYTES // (1024 * 1024)
_UNSAFE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff._-]+")


def safe_filename(filename: str) -> str:
    name = Path(str(filename)).name.strip() or "data"
    name = _UNSAFE.sub("_", name)
    return name[:100]


def decode_upload(content_base64: str) -> bytes:
    raw = content_base64.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise tabular.TableError("上传内容不是有效的 base64 数据") from exc


def _store_bytes(
    data_dir: str | Path, dataset_id: int, version_no: int, filename: str, data: bytes
) -> Path:
    folder = Path(data_dir) / "datasets" / str(dataset_id)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"v{version_no}_{safe_filename(filename)}"
    target.write_bytes(data)
    return target


def register_bytes(
    conn,
    data_dir: str | Path,
    *,
    filename: str,
    data: bytes,
    name: str | None = None,
    description: str = "",
    batch: str = "",
    collected_at: str = "",
    storage_location: str = "",
    is_offline: bool = False,
    source: str = "upload",
    note: str = "",
    license: str = "",
    storage_kind: str = "local",
) -> dict[str, Any]:
    if len(data) > tabular.MAX_UPLOAD_BYTES:
        raise tabular.TableError(f"文件超过 {MAX_UPLOAD_MB} MB，暂不支持")
    fmt = tabular.detect_format(filename)
    df = tabular.read_table(data, fmt)
    profile = tabular.profile_table(df)
    sha256 = hashlib.sha256(data).hexdigest()
    dataset_name = (name or "").strip() or Path(filename).stem or "未命名数据集"
    dataset_id = repo.create_dataset_shell(
        conn,
        dataset_name,
        description=description,
        batch=batch,
        collected_at=collected_at,
        storage_location=storage_location,
        is_offline=is_offline,
        source=str(source or ""),
        license=str(license or ""),
        storage_kind=str(storage_kind or "local"),
    )
    stored = _store_bytes(data_dir, dataset_id, 1, filename, data)
    repo.add_version(
        conn,
        dataset_id,
        filename=Path(filename).name,
        stored_path=str(stored),
        format=fmt,
        sha256=sha256,
        size_bytes=len(data),
        rows=profile["rows"],
        cols=profile["cols"],
        profile=profile,
        source=source,
        note=note,
    )
    detail = dataset_detail(conn, dataset_id)
    assert detail is not None
    return detail


def register_base64(
    conn, data_dir: str | Path, payload: dict[str, Any]
) -> dict[str, Any]:
    filename = str(payload.get("filename") or "").strip()
    if not filename:
        raise tabular.TableError("缺少文件名")
    data = decode_upload(str(payload.get("content_base64") or ""))
    return register_bytes(
        conn,
        data_dir,
        filename=filename,
        data=data,
        name=payload.get("name"),
        description=str(payload.get("description") or ""),
        batch=str(payload.get("batch") or ""),
        collected_at=str(payload.get("collected_at") or ""),
        storage_location=str(payload.get("storage_location") or ""),
        is_offline=bool(payload.get("is_offline") or False),
        source=str(payload.get("source") or "upload"),
        license=str(payload.get("license") or ""),
        storage_kind=str(payload.get("storage_kind") or "local"),
        note=str(payload.get("note") or ""),
    )


def register_path(
    conn, data_dir: str | Path, path: str, name: str | None = None
) -> dict[str, Any]:
    source = Path(str(path)).expanduser()
    if not source.is_file():
        raise tabular.TableError(f"文件不存在：{path}")
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise tabular.TableError(f"读取文件失败：{exc}") from exc
    return register_bytes(conn, data_dir, filename=source.name, data=data, name=name)


def list_datasets(conn) -> dict[str, Any]:
    items = repo.list_datasets(conn)
    return {"count": len(items), "items": items, "stats": repo.dataset_stats(conn)}


def dataset_detail(
    conn,
    dataset_id: int,
    version_id: int | None = None,
    preview_rows: int = tabular.PREVIEW_ROWS,
) -> dict[str, Any] | None:
    meta = repo.get_dataset(conn, dataset_id)
    if meta is None:
        return None
    version = repo.get_version(conn, dataset_id, version_id)
    if version_id is not None and version is None:
        raise ValueError(f"版本 {version_id} 不存在")
    grid: dict[str, Any] | None = None
    if version is not None:
        stored = repo.get_stored_path(conn, int(version["id"]))
        if stored and Path(stored).is_file():
            df = tabular.read_table_file(stored, version["format"])
            grid = tabular.df_to_grid(df, preview_rows)
        else:
            grid = None
    meta["current"] = version
    meta["grid"] = grid
    return meta


def update_metadata(conn, dataset_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    if repo.get_dataset(conn, dataset_id) is None:
        return None
    if "name" in fields and fields["name"] is not None and not str(fields["name"]).strip():
        raise ValueError("数据集名称不能为空")
    repo.update_metadata(conn, dataset_id, fields)
    return dataset_detail(conn, dataset_id)


def update_rows(
    conn,
    data_dir: str | Path,
    dataset_id: int,
    columns: list[str],
    rows: list[list[Any]],
    note: str = "",
) -> dict[str, Any]:
    meta = repo.get_dataset(conn, dataset_id)
    if meta is None:
        raise ValueError(f"数据集 {dataset_id} 不存在")
    current = repo.get_version(conn, dataset_id)
    if current is None:
        raise ValueError("数据集还没有任何版本")
    df = tabular.grid_to_df(columns, rows)
    profile = tabular.profile_table(df)
    data = tabular.write_csv_bytes(df)
    sha256 = hashlib.sha256(data).hexdigest()
    next_no = int(current["version_no"]) + 1
    stem = Path(current["filename"]).stem
    filename = f"{stem}.csv"
    stored = _store_bytes(data_dir, dataset_id, next_no, filename, data)
    repo.add_version(
        conn,
        dataset_id,
        filename=filename,
        stored_path=str(stored),
        format="csv",
        sha256=sha256,
        size_bytes=len(data),
        rows=profile["rows"],
        cols=profile["cols"],
        profile=profile,
        source="edit",
        note=note or "在线编辑",
    )
    detail = dataset_detail(conn, dataset_id)
    assert detail is not None
    return detail