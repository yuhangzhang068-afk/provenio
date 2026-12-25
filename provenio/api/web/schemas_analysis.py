"""运行记录与图件库接口的请求/响应模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RunSummary(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str = ""
    dataset_version_id: int | None = None
    version_no: int | None = None
    recipe_id: str
    recipe_name: str
    recipe_version: str = "1"
    status: str
    error: str = ""
    input_sha256: str = ""
    duration_ms: int = 0
    created_at: str
    finished_at: str = ""
    summary: list[dict[str, Any]] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    table_count: int = 0
    figure_count: int = 0


class RunDetail(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str = ""
    dataset_version_id: int | None = None
    version_no: int | None = None
    recipe_id: str
    recipe_name: str
    recipe_version: str = "1"
    status: str
    error: str = ""
    input_sha256: str = ""
    duration_ms: int = 0
    created_at: str
    finished_at: str = ""
    summary: list[dict[str, Any]] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    methods: str = ""
    tables: list[dict[str, Any]] = Field(default_factory=list)
    figures: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RunListResponse(BaseModel):
    count: int
    items: list[RunSummary]


class RunTableResponse(BaseModel):
    name: str
    file: str
    columns: list[str]
    rows: list[list[Any]]
    total_rows: int
    truncated: bool


class FigureCreateRequest(BaseModel):
    title: str = ""
    source: str = "chart"
    dataset_id: int | None = None
    version_id: int | None = None
    spec: dict[str, Any] = Field(default_factory=dict)
    style: str = "paper"
    run_id: int | None = None
    figure_name: str = ""
    note: str = ""


class FigureUpdateRequest(BaseModel):
    title: str | None = None
    style: str | None = None
    note: str | None = None
    spec: dict[str, Any] | None = None


class FigureHealthItemOut(BaseModel):
    key: str
    label: str
    status: str
    value: str = ""
    detail: str = ""
    suggestion: str = ""


class FigureHealthSummaryOut(BaseModel):
    total: int = 0
    passed: int = 0
    warnings: int = 0
    failed: int = 0
    unknown: int = 0
    all_pass: bool = False
    text: str = ""


class FigureHealthOut(BaseModel):
    summary: FigureHealthSummaryOut = Field(default_factory=FigureHealthSummaryOut)
    items: list[FigureHealthItemOut] = Field(default_factory=list)


class FigureOut(BaseModel):
    id: int
    title: str
    source: str
    dataset_id: int | None = None
    dataset_version_id: int | None = None
    spec: dict[str, Any] = Field(default_factory=dict)
    style: str = "paper"
    run_id: int | None = None
    figure_name: str = ""
    note: str = ""
    created_at: str
    dataset_name: str = ""
    recipe_name: str = ""
    revision_count: int = 0
    health: FigureHealthOut = Field(default_factory=FigureHealthOut)


class FigureListResponse(BaseModel):
    count: int
    items: list[FigureOut]


class StyleOut(BaseModel):
    key: str
    label: str
    width_mm: float
    font_scale: float
    line_scale: float


class StyleListResponse(BaseModel):
    items: list[StyleOut]


class AuditItem(BaseModel):
    id: int
    entity_type: str
    entity_id: int
    action: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class AuditListResponse(BaseModel):
    count: int
    items: list[AuditItem]
