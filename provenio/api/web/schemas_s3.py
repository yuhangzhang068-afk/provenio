"""S3-W13：图上圈选返修与示例流程响应模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from provenio.api.web.schemas_analysis import FigureOut


class SelectionBox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class FigureReviseRequest(BaseModel):
    instruction: str = Field(..., min_length=1, max_length=300)
    selection: SelectionBox | None = None


class FigureRevisionOut(BaseModel):
    id: int
    figure_id: int
    instruction: str
    selection: dict[str, Any] = Field(default_factory=dict)
    changes: dict[str, Any] = Field(default_factory=dict)
    spec_before: dict[str, Any] = Field(default_factory=dict)
    spec_after: dict[str, Any] = Field(default_factory=dict)
    title_before: str = ""
    title_after: str = ""
    created_at: str


class FigureRevisionList(BaseModel):
    count: int
    items: list[FigureRevisionOut] = Field(default_factory=list)


class FigureReviseOut(BaseModel):
    figure: FigureOut
    revision: FigureRevisionOut
    changes: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    message: str
    revision_count: int


class ExampleDatasetOut(BaseModel):
    key: str
    name: str
    filename: str
    rows: int
    cols: int
    imported_dataset_id: int | None = None


class ExamplePreview(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)


class ExampleOut(BaseModel):
    id: str
    title: str
    summary: str
    goal: str
    recipe_id: str
    recipe_name: str
    steps: list[dict[str, str]] = Field(default_factory=list)
    teaching_notes: list[str] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    datasets: list[ExampleDatasetOut] = Field(default_factory=list)
    preview: ExamplePreview
    params: dict[str, Any] = Field(default_factory=dict)
    imported: bool = False
    imported_dataset_id: int | None = None


class ExampleListOut(BaseModel):
    count: int
    items: list[ExampleOut] = Field(default_factory=list)


class ExampleImportOut(BaseModel):
    example_id: str
    title: str
    dataset_id: int
    design_dataset_id: int | None = None
    recipe_id: str
    params: dict[str, Any] = Field(default_factory=dict)
    reused: bool = False
    analysis_url: str
    message: str


class ScriptSummaryOut(BaseModel):
    recipe_id: str
    name: str
    description: str = ""
    line_count: int = 0
    sha256: str = ""


class ScriptListOut(BaseModel):
    count: int
    items: list[ScriptSummaryOut] = Field(default_factory=list)


class ScriptDetailOut(BaseModel):
    recipe_id: str
    name: str
    description: str = ""
    script: str
    line_count: int = 0
    sha256: str = ""


class ScriptEditRequest(BaseModel):
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    replacement: str = ""


class ScriptDiffLine(BaseModel):
    kind: str
    old_no: int | None = None
    new_no: int | None = None
    text: str = ""


class ScriptPreviewOut(BaseModel):
    recipe_id: str
    name: str
    start_line: int
    end_line: int
    line_count: int
    old_block: str = ""
    new_block: str = ""
    added: int = 0
    removed: int = 0
    changed: bool = False
    syntax_ok: bool = True
    syntax_error: str = ""
    diff: list[ScriptDiffLine] = Field(default_factory=list)
    old_sha256: str = ""
    new_sha256: str = ""


class ScriptApplyOut(ScriptPreviewOut):
    applied: bool = True
    message: str = ""
