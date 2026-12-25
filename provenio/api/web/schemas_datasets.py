"""PW-W1 数据工作台的接口模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DatasetVersionSummary(BaseModel):
    id: int
    version_no: int
    filename: str
    format: str
    sha256: str
    size_bytes: int
    rows: int
    cols: int
    source: str
    note: str
    created_at: str


class DatasetVersionDetail(DatasetVersionSummary):
    profile: dict[str, Any] = Field(default_factory=dict)


class DatasetMeta(BaseModel):
    id: int
    name: str
    description: str
    batch: str
    collected_at: str
    storage_location: str
    is_offline: bool
    source: str = ""
    license: str = ""
    storage_kind: str = "local"
    created_at: str
    updated_at: str


class DatasetStats(BaseModel):
    datasets: int
    versions: int
    offline: int


class DatasetSummary(DatasetMeta):
    version_count: int
    current: DatasetVersionDetail | None = None


class DatasetListResponse(BaseModel):
    count: int
    items: list[DatasetSummary]
    stats: DatasetStats


class DatasetDetail(DatasetMeta):
    version_count: int
    versions: list[DatasetVersionSummary]
    current: DatasetVersionDetail | None = None
    grid: dict[str, Any] | None = None


class UploadDatasetRequest(BaseModel):
    filename: str = Field(..., description="原始文件名（.csv / .tsv / .xlsx）")
    content_base64: str = Field(..., description="文件内容的 base64")
    name: str | None = None
    description: str = ""
    batch: str = ""
    collected_at: str = ""
    storage_location: str = ""
    is_offline: bool = False
    source: str = "upload"
    license: str = ""
    storage_kind: str = "local"
    note: str = ""


class RegisterDatasetPathRequest(BaseModel):
    path: str = Field(..., description="本机表格文件路径")
    name: str | None = None


class DatasetMetadataRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    batch: str | None = None
    collected_at: str | None = None
    storage_location: str | None = None
    is_offline: bool | None = None
    source: str | None = None
    license: str | None = None
    storage_kind: str | None = None


class UpdateRowsRequest(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    note: str = ""
