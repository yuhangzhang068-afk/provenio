"""结果与报告接口的数据模型（PW-W4）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ReportCreateRequest(BaseModel):
    title: str = ""
    run_ids: list[int]
    share: dict[str, bool] = Field(default_factory=dict)


class ReportUpdateRequest(BaseModel):
    title: str | None = None
    run_ids: list[int] | None = None
    share: dict[str, bool] | None = None


class ReportOut(BaseModel):
    id: int
    title: str
    dataset_id: int | None = None
    run_ids: list[int] = []
    share: dict[str, Any] = {}
    content_md: str = ""
    content_html: str = ""
    created_at: str
    updated_at: str


class ReportListResponse(BaseModel):
    count: int
    items: list[ReportOut]


class SiteFileOut(BaseModel):
    path: str
    bytes: int
    sha256: str


class SiteExportOut(BaseModel):
    report_id: int
    dir: str
    files: list[SiteFileOut]


class CompareRequest(BaseModel):
    run_ids: list[int] = Field(min_length=1)


class CompareItem(BaseModel):
    id: int
    recipe_id: str
    recipe_name: str
    dataset_name: str
    created_at: str
    duration_ms: int
    params: dict[str, Any] = {}


class ParamRow(BaseModel):
    key: str
    values: list[Any]


class MetricRow(BaseModel):
    label: str
    values: list[Any]


class TableShapeRow(BaseModel):
    name: str
    shapes: list[str | None]


class CompareOut(BaseModel):
    items: list[CompareItem]
    same_recipe: bool
    param_rows: list[ParamRow]
    metric_rows: list[MetricRow]
    table_rows: list[TableShapeRow]
    methods_differ: bool


class AnnotationItem(BaseModel):
    anchor: str = ""
    text: str
    author: str = ""


class AnnotationOut(BaseModel):
    id: int
    report_id: int
    anchor: str
    text: str
    author: str
    created_at: str


class AnnotationListResponse(BaseModel):
    count: int
    items: list[AnnotationOut]


class AnnotationImportRequest(BaseModel):
    annotations: list[AnnotationItem]
