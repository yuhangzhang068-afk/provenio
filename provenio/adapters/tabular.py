"""PW-W1 表格读取、自动画像与编辑序列化（csv / tsv / xlsx）。

只做纯函数式的数据转换，不碰档案库；档案库写入在 `provenio.registry.datasets`。
"""

from __future__ import annotations

import io
import math
from typing import Any

import pandas as pd
from pandas.api import types as ptypes

SUPPORTED_FORMATS = ("csv", "tsv", "xlsx")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
PREVIEW_ROWS = 50
EDIT_ROWS_LIMIT = 500
BALANCE_RATIO_THRESHOLD = 1.5
MAX_GROUP_COLUMNS = 12


class TableError(ValueError):
    """表格内容无法读取或不符合要求（中文消息直接展示给作者）。"""


def detect_format(filename: str) -> str:
    lower = str(filename).lower().strip()
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith(".tsv") or lower.endswith(".txt"):
        return "tsv"
    if lower.endswith(".xlsx"):
        return "xlsx"
    raise TableError(f"暂不支持的文件类型：{filename}（支持 csv / tsv / xlsx）")


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise TableError("表格文本编码无法识别（支持 UTF-8 与 GBK）")


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    columns: list[str] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(df.columns):
        name = str(raw).strip()
        if not name or name.startswith("Unnamed:") or name.lower() == "nan":
            name = f"列{index + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}.{seen[name]}"
        else:
            seen[name] = 1
        columns.append(name)
    df = df.copy()
    df.columns = columns
    return df


def read_table(data: bytes, fmt: str) -> pd.DataFrame:
    """把上传的字节读成 DataFrame；失败时抛 TableError。"""
    if fmt not in SUPPORTED_FORMATS:
        raise TableError(f"不支持的表格格式：{fmt}")
    if not data:
        raise TableError("文件是空的")
    try:
        if fmt == "xlsx":
            df = pd.read_excel(io.BytesIO(data), sheet_name=0, engine="openpyxl")
        else:
            text = _decode_text(data)
            sep = "\t" if fmt == "tsv" else ","
            if "\n" not in text.strip() and "\t" in text and fmt == "csv":
                sep = "\t"
            df = pd.read_csv(io.StringIO(text), sep=sep, skip_blank_lines=True)
    except TableError:
        raise
    except Exception as exc:  # pandas 的解析异常类型较多，统一转成可读消息
        raise TableError(f"表格解析失败：{exc}") from exc
    if df is None or len(df.columns) == 0:
        raise TableError("表格没有可用的列")
    if len(df) == 0:
        raise TableError("表格没有数据行")
    return _normalize_columns(df)


def read_table_file(path: str, fmt: str) -> pd.DataFrame:
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        raise TableError(f"读取文件失败：{exc}") from exc
    return read_table(data, fmt)


def write_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def column_kind(series: pd.Series) -> str:
    if ptypes.is_bool_dtype(series):
        return "boolean"
    if ptypes.is_numeric_dtype(series):
        return "numeric"
    if ptypes.is_datetime64_any_dtype(series):
        return "datetime"
    return "categorical"


def _clean(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    return value


def profile_table(df: pd.DataFrame) -> dict[str, Any]:
    """自动画像：行列数、缺失、列类型与统计、分组均衡。"""
    rows, cols = int(df.shape[0]), int(df.shape[1])
    missing_total = int(df.isna().sum().sum())
    columns: list[dict[str, Any]] = []
    group_balance: list[dict[str, Any]] = []
    for name in df.columns:
        series = df[name]
        kind = column_kind(series)
        missing = int(series.isna().sum())
        non_null = series.dropna()
        info: dict[str, Any] = {
            "name": str(name),
            "dtype": kind,
            "missing": missing,
            "missing_rate": round(missing / rows, 4) if rows else 0.0,
            "unique": int(non_null.nunique()),
        }
        if kind == "numeric":
            numeric = pd.to_numeric(non_null, errors="coerce").dropna()
            if len(numeric) > 0:
                info.update(
                    {
                        "min": _clean(numeric.min()),
                        "max": _clean(numeric.max()),
                        "mean": _clean(numeric.mean()),
                        "median": _clean(numeric.median()),
                        "std": _clean(numeric.std(ddof=1)) if len(numeric) > 1 else 0.0,
                    }
                )
        elif kind in ("categorical", "boolean"):
            counts = non_null.astype(str).value_counts().head(5)
            info["top"] = [
                {"value": str(idx), "count": int(cnt)} for idx, cnt in counts.items()
            ]
            if 2 <= info["unique"] <= MAX_GROUP_COLUMNS:
                group_counts = non_null.astype(str).value_counts()
                low = int(group_counts.min())
                high = int(group_counts.max())
                ratio = round(high / low, 3) if low > 0 else None
                group_balance.append(
                    {
                        "column": str(name),
                        "groups": [
                            {"value": str(idx), "count": int(cnt)}
                            for idx, cnt in group_counts.items()
                        ],
                        "min": low,
                        "max": high,
                        "ratio": ratio,
                        "balanced": bool(ratio is not None and ratio <= BALANCE_RATIO_THRESHOLD),
                    }
                )
        columns.append(info)
    return {
        "rows": rows,
        "cols": cols,
        "missing_cells": missing_total,
        "missing_rate": round(missing_total / (rows * cols), 4) if rows and cols else 0.0,
        "columns": columns,
        "group_balance": group_balance,
    }


def df_to_grid(df: pd.DataFrame, limit: int | None = None) -> dict[str, Any]:
    """转成前端可用的列与行（二维数组），NaN 转 null。"""
    total = int(df.shape[0])
    frame = df.head(limit) if limit is not None else df
    rows: list[list[Any]] = []
    for record in frame.itertuples(index=False, name=None):
        rows.append([_clean(value) for value in record])
    return {
        "columns": [str(col) for col in df.columns],
        "rows": rows,
        "total_rows": total,
        "truncated": bool(limit is not None and total > len(rows)),
    }


def grid_to_df(columns: list[str], rows: list[list[Any]]) -> pd.DataFrame:
    """把前端编辑后的网格还原成 DataFrame（数字文本尝试转数值）。"""
    cleaned_cols = [str(col).strip() for col in columns]
    if not cleaned_cols or any(not col for col in cleaned_cols):
        raise TableError("列名不能为空")
    if len(set(cleaned_cols)) != len(cleaned_cols):
        raise TableError("列名不能重复")
    if len(rows) > EDIT_ROWS_LIMIT:
        raise TableError(f"在线编辑最多支持 {EDIT_ROWS_LIMIT} 行，更大的表请直接上传新文件")
    normalized: list[list[Any]] = []
    for row in rows:
        if len(row) != len(cleaned_cols):
            raise TableError("每行的单元格数量必须与列数一致")
        normalized.append([None if cell is None or cell == "" else cell for cell in row])
    df = pd.DataFrame(normalized, columns=cleaned_cols)
    # 纯数字文本列转成数值，方便画像与出图
    for col in df.columns:
        series = df[col].dropna()
        if len(series) == 0:
            continue
        converted = pd.to_numeric(series, errors="coerce")
        if converted.notna().all():
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if len(df) == 0:
        raise TableError("表格至少需要一行数据")
    return df