"""REST 响应模型（波次 B · B3）。

这些模型是前端类型生成的唯一来源：`openapi.json` → `web/src/api/schema.ts`。
字段名一律英文标识，界面文案由前端负责。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Health(BaseModel):
    ok: bool
    db: str
    cards_total: int
    data_dir: str = ""
    crosscheck_configured: bool = False


class CardCounts(BaseModel):
    total: int
    by_status: dict[str, int]
    confirmed_by_user: int
    with_source_path: int


class AssetCounts(BaseModel):
    total: int
    existing: int
    missing: int
    scripts: int
    tables: int
    with_sha256: int


class JobMetric(BaseModel):
    key: str
    label: str
    value: int | float | str | None
    unit: str | None = None
    basis: str


class JobCard(BaseModel):
    id: str
    name: str
    summary: str
    metrics: list[JobMetric]
    basis: str


class JobsResponse(BaseModel):
    cards: CardCounts
    assets: AssetCounts
    tiles: list[JobMetric] = Field(default_factory=list)
    jobs: list[JobCard]


class SearchHit(BaseModel):
    result_type: Literal["card", "file"]
    card_id: int | None = None
    asset_id: int | None = None
    title: str
    summary: str = ""
    snippet: str = ""
    kind: str | None = None
    status: str | None = None
    path: str | None = None
    rel_path: str | None = None
    score: float
    updated_at: str | None = None
    matched_table: str | None = None


class SearchResponse(BaseModel):
    query: str
    count: int
    results: list[SearchHit]


class NumberRow(BaseModel):
    number_id: int
    card_id: int
    card_title: str
    value_text: str
    start_pos: int
    end_pos: int
    source_pointer: dict[str, Any] | str | None = None
    verified: int


class CardDetail(BaseModel):
    card_id: int
    title: str
    kind: str
    status: str
    summary: str
    body: str
    source_path: str | None = None
    updated_at: str | None = None
    confirmed_by_user: int
    numbers: list[NumberRow]


class FamilyProposal(BaseModel):
    id: int
    name: str
    rule: str
    members: list[str]
    successor: str | None = None
    state: str
    created_at: str | None = None


class FamilyListResponse(BaseModel):
    count: int
    proposals: list[FamilyProposal]


class FamilyActionResponse(BaseModel):
    ok: bool
    proposal_id: int
    state: str
    affected_assets: int = 0


class BindRequest(BaseModel):
    pointer: dict[str, Any] = Field(..., description="来源指针：path+locator、table 或 ledger")
    verified: bool = True


class BindResponse(BaseModel):
    ok: bool
    number_id: int
    verified: int


class OrphanItem(BaseModel):
    asset_id: int
    rel_path: str
    kind: str
    size: int
    mtime: float
    sha256: str | None = None


class OrphanResponse(BaseModel):
    total: int
    by_kind: list[dict[str, Any]]
    items: list[OrphanItem]
    basis: str


class StaleItem(BaseModel):
    card_id: int
    title: str
    source_path: str | None = None
    updated_at: str | None = None
    newer_inputs: list[dict[str, Any]]
    reason: str


class StaleResponse(BaseModel):
    total: int
    items: list[StaleItem]
    basis: str


class GraphNode(BaseModel):
    id: str
    type: str
    label: str
    kind: str | None = None
    rel_path: str | None = None
    status: str | None = None
    sha256: str | None = None
    mtime: float | None = None
    missing: bool = False


class GraphEdge(BaseModel):
    source: str
    target: str
    label: str | None = None


class ProvenanceResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ScanEvent(BaseModel):
    step: str
    title: str
    detail: str = ""
    elapsed_s: float | None = None
    done: bool = False
    payload: dict[str, Any] | None = None


# ---- PF1 数字溯源与待处理 ----


class ManuscriptCounts(BaseModel):
    total: int
    unique: int
    ambiguous: int
    no_source: int
    unbound: int
    confirmed: int
    stale: int
    mismatch: int
    with_candidate: int
    candidate_coverage: float
    unique_rate: float


class ManuscriptSummary(BaseModel):
    id: int
    title: str
    path: str
    format: str
    sha256: str
    tables_dir: str
    created_at: str
    updated_at: str
    counts: ManuscriptCounts


class ManuscriptListResponse(BaseModel):
    count: int
    items: list[ManuscriptSummary]


class ClaimCandidate(BaseModel):
    table_path: str
    sheet: str | None = None
    cell: str
    value_text: str
    value_number: float


class ClaimFile(BaseModel):
    role: str
    path: str
    sha256: str
    exists: bool
    changed: bool


class ClaimEvent(BaseModel):
    id: int
    ts: str
    action: str
    detail: dict[str, Any]


class ClaimRow(BaseModel):
    id: int
    manuscript_id: int
    manuscript_title: str
    manuscript_path: str
    tables_dir: str
    ordinal: int
    line: int
    char_start: int
    char_end: int
    value_text: str
    number: float
    unit: str | None = None
    kind: str
    context: str
    line_text: str = ""
    match_status: str
    candidate_total: int
    status: str
    source_path: str | None = None
    source_sheet: str | None = None
    source_cell: str | None = None
    source_value: str | None = None
    script_path: str | None = None
    input_paths: list[str] = Field(default_factory=list)
    confirmed_at: str | None = None
    stale_reason: str | None = None
    crosscheck_verdict: str | None = None
    crosscheck_detail: str | None = None
    crosscheck_at: str | None = None
    candidates: list[ClaimCandidate] = Field(default_factory=list)
    files: list[ClaimFile] = Field(default_factory=list)
    events: list[ClaimEvent] = Field(default_factory=list)


class TableSuggestions(BaseModel):
    scripts: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)


class ManuscriptDetail(ManuscriptSummary):
    claims: list[ClaimRow]
    table_context: dict[str, TableSuggestions] = Field(default_factory=dict)


class RegisterManuscriptRequest(BaseModel):
    path: str = Field(..., description="稿件文件的本机路径（md / txt / docx）")
    tables_dir: str = Field(..., description="结果表目录（csv / xlsx）")
    title: str | None = None


class ConfirmClaimRequest(BaseModel):
    table_path: str
    sheet: str | None = None
    cell: str
    script_path: str | None = None
    input_paths: list[str] = Field(default_factory=list)


class StaleChanged(BaseModel):
    role: str
    path: str
    before: str
    after: str


class StaleClaim(BaseModel):
    claim_id: int
    manuscript_id: int
    manuscript_title: str
    value_text: str
    reason: str
    changed: list[StaleChanged] = Field(default_factory=list)


class StalenessResult(BaseModel):
    manuscript_id: int | None = None
    stale_count: int
    stale: list[StaleClaim]


class CrosscheckResultItem(BaseModel):
    claim_id: int | None = None
    verdict: str
    detail: str
    expected: Any = None
    actual: Any = None
    text: str | None = None


class CrosscheckResponse(BaseModel):
    manuscript_id: int
    checked: int
    summary: dict[str, int]
    pack_sha256: str | None = None
    results: list[CrosscheckResultItem]


class PendingCounts(BaseModel):
    unbound_unique: int
    unbound_ambiguous: int
    unbound_no_source: int
    unbound: int
    stale: int
    mismatch: int


class PendingItem(BaseModel):
    claim_id: int
    manuscript_id: int
    manuscript_title: str
    line: int
    value_text: str
    unit: str | None = None
    kind: str
    context: str
    match_status: str
    status: str
    crosscheck_verdict: str | None = None
    candidate_total: int
    reason: str
    action: str


class PendingResponse(BaseModel):
    counts: PendingCounts
    count: int
    items: list[PendingItem]


class ReviewCrosscheck(BaseModel):
    status: str
    checked: int = 0
    message: str = ""
    summary: dict[str, Any] = Field(default_factory=dict)
    pack_sha256: str | None = None


class ReviewFinding(BaseModel):
    claim_id: int
    line: int
    value_text: str
    unit: str | None = None
    context: str
    status: str
    crosscheck_verdict: str | None = None
    source_path: str | None = None
    source_cell: str | None = None
    category: str
    severity: str
    reason: str
    action: str


class ReviewFileRef(BaseModel):
    role: str
    path: str
    sha256: str
    exists: bool
    changed: bool


class ReviewClaim(BaseModel):
    claim_id: int
    ordinal: int
    line: int
    value_text: str
    unit: str | None = None
    kind: str | None = None
    context: str
    line_text: str = ""
    status: str
    match_status: str
    candidate_total: int
    source_path: str | None = None
    source_sheet: str | None = None
    source_cell: str | None = None
    source_value: str | None = None
    script_path: str | None = None
    input_paths: list[str] = Field(default_factory=list)
    confirmed_at: str | None = None
    stale_reason: str | None = None
    crosscheck_verdict: str | None = None
    crosscheck_detail: str | None = None
    files: list[ReviewFileRef] = Field(default_factory=list)


class ReviewFile(BaseModel):
    path: str
    size: int
    sha256: str


class ReviewReport(BaseModel):
    schema_name: str = Field(alias="schema")
    manuscript_id: int
    title: str
    path: str
    format: str
    manuscript_sha256: str
    tables_dir: str
    generated_at: str
    counts: ManuscriptCounts
    crosscheck: ReviewCrosscheck
    required_count: int
    warning_count: int
    findings: list[ReviewFinding]
    claims: list[ReviewClaim]
    data_availability: str
    files: list[ReviewFile]
    package_dir: str
    zip_path: str
    download_url: str

    model_config = {"populate_by_name": True}
