/**
 * 接口客户端：所有请求都打到本机 `/api`，不连任何外部服务。
 * 类型来自 `src/api/schema.ts`（由 `docs/openapi.json` 自动生成）。
 */

import type { components } from "./schema";

export type Schemas = components["schemas"];
export type JobsResponse = Schemas["JobsResponse"];
export type SearchResponse = Schemas["SearchResponse"];
export type SearchHit = Schemas["SearchHit"];
export type CardDetail = Schemas["CardDetail"];
export type NumberRow = Schemas["NumberRow"];
export type FamilyListResponse = Schemas["FamilyListResponse"];
export type OrphanResponse = Schemas["OrphanResponse"];
export type StaleResponse = Schemas["StaleResponse"];
export type ProvenanceResponse = Schemas["ProvenanceResponse"];
export type ManuscriptListResponse = Schemas["ManuscriptListResponse"];
export type ManuscriptSummary = Schemas["ManuscriptSummary"];
export type ManuscriptDetail = Schemas["ManuscriptDetail"];
export type ClaimRow = Schemas["ClaimRow"];
export type StalenessResult = Schemas["StalenessResult"];
export type CrosscheckResponse = Schemas["CrosscheckResponse"];
export type PendingResponse = Schemas["PendingResponse"];
export type ReviewReport = Schemas["ReviewReport"];
export type DatasetListResponse = Schemas["DatasetListResponse"];
export type DatasetSummary = Schemas["DatasetSummary"];
export type DatasetDetail = Schemas["DatasetDetail"];
export type DatasetVersionSummary = Schemas["DatasetVersionSummary"];
export type DatasetVersionDetail = Schemas["DatasetVersionDetail"];
export type DatasetProfile = NonNullable<DatasetVersionDetail["profile"]>;
export type Health = Schemas["Health"];
export type RunSummary = Schemas["RunSummary"];
export type RunDetail = Schemas["RunDetail"];
export type RunListResponse = Schemas["RunListResponse"];
export type RunTableResponse = Schemas["RunTableResponse"];
export type FigureOut = Schemas["FigureOut"];
export type FigureListResponse = Schemas["FigureListResponse"];
export type FigureCreateRequest = Schemas["FigureCreateRequest"];
export type StyleOut = Schemas["StyleOut"];
export type StyleListResponse = Schemas["StyleListResponse"];
export type ReportOut = Schemas["ReportOut"];
export type ReportListResponse = Schemas["ReportListResponse"];
export type CompareOut = Schemas["CompareOut"];
export type SiteExportOut = Schemas["SiteExportOut"];
export type AnnotationListResponse = Schemas["AnnotationListResponse"];
export type ConsistencyResponse = Schemas["ConsistencyResponse"];
export type LibrarySummary = Schemas["LibrarySummary"];
export type LibraryPaper = Schemas["LibraryPaper"];
export type LibraryPaperList = Schemas["LibraryPaperList"];
export type LibraryPassage = Schemas["LibraryPassage"];
export type LibraryPassageList = Schemas["LibraryPassageList"];
export type LibraryReadingList = Schemas["LibraryReadingList"];
export type PublicDatasetCatalog = Schemas["PublicDatasetCatalog"];
export type PublicDatasetRegisterOut = Schemas["PublicDatasetRegisterOut"];
export type RunCheckMap = Schemas["RunCheckMap"];
export type RunCheckOut = Schemas["RunCheckOut"];
export type ExecutionListOut = Schemas["ExecutionListOut"];
export type ExecutionDetailOut = Schemas["ExecutionDetailOut"];
export type ExecutionRecordOut = Schemas["ExecutionRecordOut"];
export type ExecutionArtifactOut = Schemas["ExecutionArtifactOut"];
export type FigureRevisionOut = Schemas["FigureRevisionOut"];
export type FigureRevisionList = Schemas["FigureRevisionList"];
export type FigureReviseOut = Schemas["FigureReviseOut"];
export type FigureHealthOut = Schemas["FigureHealthOut"];
export type EnvironmentOut = Schemas["EnvironmentOut"];
export type EnvironmentListOut = Schemas["EnvironmentListOut"];
export type FileListOut = Schemas["FileListOut"];
export type FileItemOut = Schemas["FileItemOut"];
export type FileTextOut = Schemas["FileTextOut"];

async function errorDetail(response: Response): Promise<string> {
  const text = await response.text();
  try {
    const parsed = JSON.parse(text) as { detail?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch {
    // 非 JSON 响应，直接用原文
  }
  return text.slice(0, 200);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    throw new Error(await errorDetail(response));
  }
  return (await response.json()) as T;
}

export const api = {
  jobs: () => request<JobsResponse>("/api/jobs"),
  lineage: () =>
    request<{
      nodes: Array<{ id: string; kind: string; label: string; status: string; detail: string; href: string }>;
      edges: Array<{ source: string; target: string; kind: string }>;
      counts: { nodes: number; edges: number };
    }>("/api/s6/lineage"),
  runCompare: (left: number, right: number) =>
    request<{
      left: number; right: number; different: number; same: number;
      rows: Array<{ field: string; group: string; left: unknown; right: unknown; same: boolean }>;
    }>(`/api/s6/runs/compare?left=${left}&right=${right}`),
  versionDiff: (left: number, right: number) =>
    request<{
      left: { id: number; title: string; claims: unknown[] };
      right: { id: number; title: string; claims: unknown[] };
      changes: Array<{ kind: string; left: Array<{ value_text: string }>; right: Array<{ value_text: string }> }>;
      counts: { left: number; right: number; added: number; removed: number };
      unified: string;
    }>(`/api/s6/versions/diff?left=${left}&right=${right}`),
  batchConfirmClaims: (manuscriptId: number, claimIds: number[]) =>
    request<{ ok: boolean; confirmed_count: number; confirmed: Array<{ claim_id: number; value_text: string }>; skipped: Array<{ claim_id: number; reason: string }> }>(
      `/api/s6/manuscripts/${manuscriptId}/claims/batch-confirm`,
      { method: "POST", body: JSON.stringify({ claim_ids: claimIds }) },
    ),
  libraryDedupe: (merge = false) =>
    request<{ total: number; duplicate_count: number; merged: number; duplicate_groups: Array<Array<{ card_id: number; title: string }>> }>(
      "/api/s6/library/dedupe",
      { method: "POST", body: JSON.stringify({ merge }) },
    ),
  hashManifest: () =>
    request<{ schema: string; generated_at: string; count: number; items: Array<{ kind: string; id: number; name: string; sha256: string }> }>("/api/s6/export/hash-manifest"),
  backupExport: (label = "manual") =>
    request<{ file: string; sha256: string; size_bytes: number; created_at: string }>(
      "/api/s6/backup/export",
      { method: "POST", body: JSON.stringify({ label }) },
    ),
  reportPdf: async (id: number) => {
    const res = await fetch(`/api/s6/reports/${id}/pdf`, { method: "POST" });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = (await res.json()) as { detail?: string };
        detail = body.detail ?? detail;
      } catch {
        /* 非 JSON 错误 */
      }
      throw new Error(detail);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener");
    return { ok: true, size: blob.size };
  },
  historyActions: () => request<{ actions: Array<{ id: number; label: string; state: string }> }>("/api/s6/history/actions"),
  historyUndo: () => request<{ ok: boolean; label: string }>("/api/s6/history/undo", { method: "POST" }),
  historyRedo: () => request<{ ok: boolean; label: string }>("/api/s6/history/redo", { method: "POST" }),
  traceBand: () =>
    request<{
      stations: Array<{ id: string; label: string; path: string; total: number; ok: number; warn: number; bad: number }>;
    }>("/api/seal/trace-band"),
  ledger: (params: { kind?: string; actor?: string; q?: string; limit?: number } = {}) => {
    const search = new URLSearchParams();
    if (params.kind) search.set("kind", params.kind);
    if (params.actor) search.set("actor", params.actor);
    if (params.q) search.set("q", params.q);
    if (params.limit) search.set("limit", String(params.limit));
    return request<{
      count: number;
      events: Array<{ id: number; ts: string; actor: string; kind: string; action: string; entity_id: number; summary: string; detail: Record<string, unknown> }>;
    }>(`/api/seal/ledger?${search.toString()}`);
  },
  health: () => request<Health>("/api/health"),
  search: (q: string, limit = 20) =>
    request<SearchResponse>(`/api/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  card: (cardId: number) => request<CardDetail>(`/api/cards/${cardId}`),
  numbers: (limit = 200) => request<NumberRow[]>(`/api/numbers?limit=${limit}`),
  bindNumber: (numberId: number, pointer: Record<string, unknown>, verified = true) =>
    request<{ ok: boolean; number_id: number; verified: number }>(
      `/api/numbers/${numberId}/bind`,
      { method: "POST", body: JSON.stringify({ pointer, verified }) },
    ),
  families: (state = "proposed") =>
    request<FamilyListResponse>(`/api/families?state=${encodeURIComponent(state)}`),
  confirmFamily: (proposalId: number) =>
    request<{ ok: boolean; state: string; affected_assets: number }>(
      `/api/families/${proposalId}/confirm`,
      { method: "POST" },
    ),
  rejectFamily: (proposalId: number) =>
    request<{ ok: boolean; state: string }>(`/api/families/${proposalId}/reject`, {
      method: "POST",
    }),
  orphans: (limit = 50) => request<OrphanResponse>(`/api/orphans?limit=${limit}`),
  stale: (limit = 50) => request<StaleResponse>(`/api/stale?limit=${limit}`),
  provenance: (cardId: number) => request<ProvenanceResponse>(`/api/provenance/${cardId}`),
  // —— PF1：稿件数字溯源 / 过期 / 一致性 / 待处理 ——
  manuscripts: () => request<ManuscriptListResponse>("/api/manuscripts"),
  manuscript: (id: number) => request<ManuscriptDetail>(`/api/manuscripts/${id}`),
  registerManuscript: (body: { path: string; tables_dir: string; title?: string | null }) =>
    request<ManuscriptDetail>("/api/manuscripts", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  confirmClaim: (
    manuscriptId: number,
    claimId: number,
    body: {
      table_path: string;
      sheet?: string | null;
      cell: string;
      script_path?: string | null;
      input_paths: string[];
    },
  ) =>
    request<ClaimRow>(`/api/manuscripts/${manuscriptId}/claims/${claimId}/confirm`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  claimProvenance: (manuscriptId: number, claimId: number) =>
    request<ClaimRow>(
      `/api/manuscripts/${manuscriptId}/claims/${claimId}/provenance`,
    ),
  unbindClaim: (manuscriptId: number, claimId: number) =>
    request<ClaimRow>(`/api/manuscripts/${manuscriptId}/claims/${claimId}/unbind`, {
      method: "POST",
    }),
  checkStaleness: (manuscriptId: number) =>
    request<StalenessResult>(`/api/manuscripts/${manuscriptId}/staleness`, {
      method: "POST",
    }),
  crosscheckManuscript: (manuscriptId: number) =>
    request<CrosscheckResponse>(`/api/manuscripts/${manuscriptId}/crosscheck`, {
      method: "POST",
    }),
  reviewManuscript: (manuscriptId: number) =>
    request<ReviewReport>(`/api/manuscripts/${manuscriptId}/review`, {
      method: "POST",
    }),
  auditPackageUrl: (manuscriptId: number) =>
    `/api/manuscripts/${manuscriptId}/audit-package`,
  pending: () => request<PendingResponse>("/api/pending"),

  // —— PW-W1：数据工作台与快速出图 ——
  datasets: () => request<DatasetListResponse>("/api/datasets"),
  dataset: (id: number, versionId?: number | null) =>
    request<DatasetDetail>(
      `/api/datasets/${id}${versionId ? `?version_id=${versionId}` : ""}`,
    ),
  uploadDataset: (body: {
    filename: string;
    content_base64: string;
    name?: string | null;
    description?: string;
    batch?: string;
    collected_at?: string;
    storage_location?: string;
    is_offline?: boolean;
  }) =>
    request<DatasetDetail>("/api/datasets", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateDataset: (
    id: number,
    body: {
      name?: string;
      description?: string;
      batch?: string;
      collected_at?: string;
      storage_location?: string;
      is_offline?: boolean;
    },
  ) =>
    request<DatasetDetail>(`/api/datasets/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  updateDatasetRows: (
    id: number,
    body: { columns: string[]; rows: (string | number | null)[][]; note?: string },
  ) =>
    request<DatasetDetail>(`/api/datasets/${id}/rows`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // —— PW-W2：运行记录（只读） ——
  runs: (datasetId?: number | null, limit = 50) =>
    request<RunListResponse>(
      `/api/runs?limit=${limit}${datasetId ? `&dataset_id=${datasetId}` : ""}`,
    ),
  run: (id: number) => request<RunDetail>(`/api/runs/${id}`),
  deleteRun: (id: number) =>
    request<{ ok: boolean }>(`/api/runs/${id}`, { method: "DELETE" }),
  runTable: (runId: number, name: string) =>
    request<RunTableResponse>(
      `/api/runs/${runId}/tables/${encodeURIComponent(name)}`,
    ),
  runFileUrl: (runId: number, relPath: string, bust?: string | number) =>
    `/api/runs/${runId}/files/${relPath}${bust !== undefined ? `?v=${bust}` : ""}`,

  // —— PW-W3：图件库与出图风格 ——
  styles: () => request<StyleListResponse>("/api/styles"),
  figures: (params?: { query?: string; dataset_id?: number | null; style?: string; limit?: number }) => {
    const search = new URLSearchParams();
    if (params?.query) search.set("query", params.query);
    if (params?.dataset_id) search.set("dataset_id", String(params.dataset_id));
    if (params?.style) search.set("style", params.style);
    search.set("limit", String(params?.limit ?? 100));
    return request<FigureListResponse>(`/api/figures?${search.toString()}`);
  },
  createFigure: (body: Partial<FigureCreateRequest>) =>
    request<FigureOut>("/api/figures", {
      method: "POST",
      body: JSON.stringify({ source: "chart", ...body }),
    }),
  figure: (id: number) => request<FigureOut>(`/api/figures/${id}`),
  updateFigure: (
    id: number,
    body: { title?: string; style?: string; note?: string; spec?: Record<string, unknown> },
  ) =>
    request<FigureOut>(`/api/figures/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteFigure: (id: number) =>
    request<{ ok: boolean }>(`/api/figures/${id}`, { method: "DELETE" }),
  figureRenderUrl: (
    id: number,
    params?: { format?: string; style?: string; width_mm?: number; download?: boolean; v?: number },
  ) => {
    const search = new URLSearchParams();
    search.set("format", params?.format ?? "svg");
    if (params?.style) search.set("style", params.style);
    if (params?.width_mm) search.set("width_mm", String(params.width_mm));
    if (params?.download) search.set("download", "true");
    if (params?.v !== undefined) search.set("v", String(params.v));
    return `/api/figures/${id}/render?${search.toString()}`;
  },

  // —— PW-W4：结果对比、报告、老师站点与批注 ——
  compareRuns: (runIds: number[]) =>
    request<CompareOut>("/api/compare-runs", {
      method: "POST",
      body: JSON.stringify({ run_ids: runIds }),
    }),
  reports: (limit = 50) => request<ReportListResponse>(`/api/reports?limit=${limit}`),
  createReport: (body: { title: string; run_ids: number[]; share: Record<string, boolean> }) =>
    request<ReportOut>("/api/reports", { method: "POST", body: JSON.stringify(body) }),
  updateReport: (
    id: number,
    body: { title?: string; run_ids?: number[]; share?: Record<string, boolean> },
  ) =>
    request<ReportOut>(`/api/reports/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteReport: (id: number) =>
    request<{ ok: boolean }>(`/api/reports/${id}`, { method: "DELETE" }),
  exportSite: (id: number) =>
    request<SiteExportOut>(`/api/reports/${id}/site`, { method: "POST" }),
  siteUrl: (id: number) => `/api/reports/${id}/site`,
  crateUrl: (id: number) => `/api/reports/${id}/crate`,
  reportAnnotations: (id: number) =>
    request<AnnotationListResponse>(`/api/reports/${id}/annotations`),
  importAnnotations: (id: number, body: { content?: string; annotations?: unknown[] }) =>
    request<AnnotationListResponse>(`/api/reports/${id}/annotations`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // —— W7：底座一致性徽标与文献库 ——
  consistencyStatus: () => request<ConsistencyResponse>("/api/consistency-status"),
  librarySummary: () => request<LibrarySummary>("/api/library/summary"),
  libraryPapers: () => request<LibraryPaperList>("/api/library/papers"),
  libraryPassages: (query = "", limit = 20) => {
    const search = new URLSearchParams();
    if (query.trim()) search.set("query", query.trim());
    search.set("limit", String(limit));
    return request<LibraryPassageList>(`/api/library/passages?${search.toString()}`);
  },
  libraryReadingList: () => request<LibraryReadingList>("/api/library/reading-list"),
  libraryImport: (body: { path: string; title?: string; corpus?: string }) =>
    request<LibraryPaper>("/api/library/import", { method: "POST", body: JSON.stringify(body) }),

  // —— S3-W11：公开数据集登记与运行 crosscheck ——
  publicDatasets: () => request<PublicDatasetCatalog>("/api/public-datasets"),
  registerPublicDataset: (publicId: string) =>
    request<PublicDatasetRegisterOut>(`/api/public-datasets/${encodeURIComponent(publicId)}/register`, {
      method: "POST",
    }),
  runChecks: () => request<RunCheckMap>("/api/run-checks"),
  runCrosscheck: (runId: number) =>
    request<RunCheckOut>(`/api/runs/${runId}/crosscheck`, { method: "POST" }),

  // —— S3-W12：执行记录与文件区 ——
  executions: (limit = 50) => request<ExecutionListOut>(`/api/executions?limit=${limit}`),
  execution: (runId: number) => request<ExecutionDetailOut>(`/api/executions/${runId}`),
  files: (category = "all") =>
    request<FileListOut>(`/api/files?category=${encodeURIComponent(category)}`),
  fileText: (path: string) =>
    request<FileTextOut>(`/api/files/text?path=${encodeURIComponent(path)}`),

  // —— S3-W13：图上圈选返修 ——
  reviseFigure: (id: number, body: { instruction: string; selection?: { x0: number; y0: number; x1: number; y1: number } | null }) =>
    request<FigureReviseOut>(`/api/figures/${id}/revise`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  figureRevisions: (id: number) => request<FigureRevisionList>(`/api/figures/${id}/revisions`),
  // —— S3-W15：执行环境抽象 ——
  environments: () => request<EnvironmentListOut>("/api/environments"),
  createEnvironment: (body: {
    name: string;
    host: string;
    port: number;
    username: string;
    credential_env: string;
    remote_dir: string;
  }) => request<EnvironmentOut>("/api/environments", { method: "POST", body: JSON.stringify(body) }),
  deleteEnvironment: (id: number) =>
    request<{ ok: boolean }>(`/api/environments/${id}`, { method: "DELETE" }),

  startScan: () =>
    request<{ step: string; title: string }>("/api/scan/incremental", { method: "POST" }),
};
