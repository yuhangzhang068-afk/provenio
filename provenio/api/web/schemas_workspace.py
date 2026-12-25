"""执行记录页与文件区的响应模型（S3-W12）。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from provenio.api.web.schemas_analysis import RunDetail


class ExecutionRecordOut(BaseModel):
    run_id: int
    exit_code: int
    script_kind: str
    script: str = ""
    command: list[str] = Field(default_factory=list)
    stdout_tail: str = ""
    stderr_tail: str = ""
    recorded_at: str = ""
    legacy: bool = False


class ExecutionArtifactOut(BaseModel):
    rel_path: str
    name: str
    kind: str
    size_bytes: int
    modified_at: str = ""
    link: str


class ExecutionDetailOut(BaseModel):
    run: RunDetail
    execution: ExecutionRecordOut
    artifacts: list[ExecutionArtifactOut] = Field(default_factory=list)
    artifact_counts: dict[str, int] = Field(default_factory=dict)


class ExecutionListItem(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str = ""
    recipe_id: str
    recipe_name: str
    status: str
    exit_code: int
    duration_ms: int = 0
    input_sha256: str = ""
    created_at: str
    table_count: int = 0
    figure_count: int = 0
    script_kind: str = "module"
    artifact_count: int = 0


class ExecutionListOut(BaseModel):
    count: int
    items: list[ExecutionListItem]


class FileItemOut(BaseModel):
    id: str
    category: str
    category_label: str
    name: str
    detail: str = ""
    rel_path: str
    size_bytes: int = 0
    modified_at: str = ""
    link: str = ""
    exists: bool = True
    preview: bool = False


class FileListOut(BaseModel):
    category: str
    counts: dict[str, int] = Field(default_factory=dict)
    count: int
    items: list[FileItemOut]


class FileTextOut(BaseModel):
    path: str
    text: str
    truncated: bool = False


class ReproduceOut(BaseModel):
    run: RunDetail
    same_input: bool = False
    message: str = ""
