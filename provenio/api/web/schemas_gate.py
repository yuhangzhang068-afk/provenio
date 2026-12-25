"""公开数据集目录/登记与运行核对的接口模型（S3-W11）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class PublicDatasetFile(BaseModel):
    role: str = ""
    name: str = ""
    path: str = ""


class PublicDatasetItem(BaseModel):
    id: str
    name: str
    kind: str
    placeholder: bool = False
    ready: bool = True
    provider: str = ""
    description: str = ""
    organism: str = ""
    samples: int | str | None = None
    files: list[PublicDatasetFile] = Field(default_factory=list)
    not_ready_reason: str = ""
    registered_counts_id: int | None = None
    registered_design_id: int | None = None


class PublicDatasetCatalog(BaseModel):
    ready: bool
    source: str
    reason: str = ""
    placeholder: bool
    count: int
    items: list[PublicDatasetItem]


class PublicDatasetRegisterOut(BaseModel):
    public_id: str
    placeholder: bool
    label: str
    dataset_id: int
    design_dataset_id: int
    dataset_name: str
    design_dataset_name: str
    message: str


class RunCheckOut(BaseModel):
    run_id: int
    status: str
    verified: int
    total: int
    detail: dict[str, Any] = Field(default_factory=dict)
    checked_at: str = ""


class RunCheckMap(BaseModel):
    checks: dict[str, RunCheckOut]
