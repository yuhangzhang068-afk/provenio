"""PDF 全文与文档元数据解析适配器（TL2.1）：封装 pypdf，不依赖档案层。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

METADATA_KEYS = {
    "title": "/Title",
    "author": "/Author",
    "subject": "/Subject",
    "creator": "/Creator",
    "producer": "/Producer",
    "creation_date": "/CreationDate",
}


@dataclass(frozen=True)
class PdfExtraction:
    pages: list[str]
    metadata: dict[str, Any] = field(default_factory=dict)
    page_count: int = 0


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def extract_pdf(path: str | Path, *, max_pages: int | None = None) -> PdfExtraction:
    """用 pypdf 按页提取文本与文档元数据；页码从 1 开始对应 pages 下标 0。"""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    raw_metadata = reader.metadata or {}
    metadata: dict[str, Any] = {}
    for key, pdf_key in METADATA_KEYS.items():
        value = raw_metadata.get(pdf_key)
        metadata[key] = str(value).strip() if value is not None else ""
    total = len(reader.pages)
    limit = total if max_pages is None else min(total, max_pages)
    pages: list[str] = []
    for index in range(limit):
        text = reader.pages[index].extract_text() or ""
        pages.append(normalize_newlines(text))
    return PdfExtraction(pages=pages, metadata=metadata, page_count=total)
