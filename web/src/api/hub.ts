/** 个人研究数据台账接口客户端与类型（全部走本机 /api/researchhub）。 */

export interface HubFile {
  id: number;
  rel_path: string;
  name: string;
  category: string;
  ext: string;
  size_bytes: number;
  mtime: number;
  sha256?: string | null;
  hash_status?: string;
  task_no: string;
  file_date: string;
  parent_dir?: string;
}

export interface HubScan {
  id: number;
  root_path: string;
  started_at: string;
  finished_at: string;
  duration_ms: number;
  files_total: number;
  total_bytes: number;
  hashed: number;
  skipped_large: number;
  skipped_other: number;
  skipped_dirs: number;
  skipped_symlinks: number;
  hash_limit_bytes: number;
}

export interface HubFinding {
  id: number;
  kind: string;
  severity: string;
  title: string;
  detail: string;
  task_no: string;
  file_ids_json: string;
  verified?: number;
  created_at: string;
}

export interface HubLink {
  id: number;
  figure_file_id: number;
  data_file_id: number | null;
  script_file_id: number | null;
  manuscript_file_id: number | null;
  chapter: string;
  confidence: number;
  status: string;
  note: string;
  figure_name: string;
  figure_path: string;
  data_name: string | null;
  data_path?: string | null;
  script_name: string | null;
  script_path?: string | null;
  manuscript_name: string | null;
  manuscript_path?: string | null;
}

export interface HubChainItem {
  id: number;
  rel_path?: string;
  name: string;
  category?: string;
  ext?: string;
  size_bytes?: number;
  mtime?: number;
  task_no?: string | null;
  file_date?: string | null;
  role: string;
}

export interface HubProvenance {
  file: HubFile;
  chain: HubChainItem[];
  links: Array<{
    id: number;
    figure_file_id: number;
    data_file_id: number | null;
    script_file_id: number | null;
    manuscript_file_id: number | null;
    chapter: string;
    confidence: number;
    status: string;
    note: string;
  }>;
  siblings: HubFile[];
}

export interface HubOverview {
  schema: string;
  scan: HubScan | null;
  categories: Array<{ category: string; count: number; size_bytes: number }>;
  findings_counts: Record<string, number>;
  findings: HubFinding[];
  links: { total: number; confirmed: number; auto: number; pending: number };
  default_root?: string;
}

export interface HubTree {
  categories: Array<{
    category: string;
    count: number;
    size_bytes: number;
    dirs: Array<{ category: string; parent_dir: string; count: number; size_bytes: number; skipped_large: number }>;
    dirs_total: number;
  }>;
}

export interface HubLatest {
  query: string;
  latest: HubFile | null;
  ancestors: HubFile[];
  match_count?: number;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      /* 非 JSON 错误 */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const hubApi = {
  overview: () => request<HubOverview>("/api/researchhub/overview"),
  scan: (root?: string) =>
    request<{ scan_id: number; duration_ms: number; files_total: number }>("/api/researchhub/scan", {
      method: "POST",
      body: JSON.stringify(root ? { root } : {}),
    }),
  tree: () => request<HubTree>("/api/researchhub/tree"),
  files: (params: { category?: string; q?: string; dir?: string; limit?: number } = {}) => {
    const search = new URLSearchParams();
    if (params.category) search.set("category", params.category);
    if (params.q) search.set("q", params.q);
    if (params.dir) search.set("dir", params.dir);
    search.set("limit", String(params.limit ?? 120));
    return request<{ count: number; total: number; items: HubFile[] }>(
      `/api/researchhub/files?${search.toString()}`,
    );
  },
  findings: (kind = "", limit = 80) =>
    request<{ count: number; items: HubFinding[] }>(
      `/api/researchhub/findings?kind=${encodeURIComponent(kind)}&limit=${limit}`,
    ),
  verifyFinding: (id: number, verified: boolean) =>
    request<HubFinding>(`/api/researchhub/findings/${id}/verify`, {
      method: "POST",
      body: JSON.stringify({ verified }),
    }),
  links: (status = "", limit = 100) =>
    request<{ count: number; items: HubLink[] }>(
      `/api/researchhub/links?status=${encodeURIComponent(status)}&limit=${limit}`,
    ),
  confirmLink: (id: number, chapter: string) =>
    request<{ id: number; status: string; chapter: string }>(`/api/researchhub/links/${id}/confirm`, {
      method: "POST",
      body: JSON.stringify({ chapter }),
    }),
  provenance: (fileId: number) => request<HubProvenance>(`/api/researchhub/provenance/${fileId}`),
  latest: (q: string) => request<HubLatest>(`/api/researchhub/latest?q=${encodeURIComponent(q)}`),
};

export interface HubKnowledgeRef {
  id: number;
  title: string;
  kind: string;
  source_path: string;
  links: Array<{ id: number; target_type: string; target_id: number; note: string }>;
}

export interface HubProvenanceExtra extends HubProvenance {
  knowledge?: HubKnowledgeRef[];
  runs?: Array<{ run_id: number; recipe_id: string; recipe_name: string; status: string; input_sha256: string; hub_file_path: string }>;
}

export interface HubRawView {
  total: number;
  groups: Array<{
    group: string;
    count: number;
    files: Array<{
      id: number;
      name: string;
      rel_path: string;
      task_no: string;
      file_date: string;
      size_bytes: number;
      sha256?: string | null;
      hash_status: string;
      processed: Array<{ id: number; name: string; category: string; rel_path: string }>;
      used_by_figures: Array<{ link_id: number; figure_name: string; script_name: string }>;
      used_by_runs: Array<{ run_id: number; recipe_name: string; status: string }>;
    }>;
  }>;
}

export interface HubTablePreview {
  file: { id: number; name: string; rel_path: string; ext: string; task_no: string; file_date: string; size_bytes: number };
  columns: string[];
  column_stats: Array<{ name: string; non_null: number; unique: number; numeric: boolean; min: number | null; max: number | null; mean: number | null }>;
  rows: string[][];
  shown_rows: number;
  matched_rows: number;
  full_rows: number;
  truncated: boolean;
  filter: { column: string; q: string };
}

export interface HubSearchResult {
  query: string;
  files: HubFile[];
  fulltext: Array<{ entry_id: number; title: string; kind: string; source_path: string; location: string; snippet: string }>;
  semantic: Array<{ entry_id: number; title: string; kind: string; source_path: string; location: string; snippet: string; score: number; lexical: number; semantic: number }>;
}

export interface HubAnalyzeResult {
  run_id: number;
  status: string;
  dataset_id: number;
  hub_file_id: number | null;
  input_sha256: string;
  package: { figure_count?: number; delivery_version?: string; figures?: Array<{ title?: string; url?: string }> };
  check: { status?: string; verified?: number; total?: number };
}

export const hubExtraApi = {
  provenance: (fileId: number) => request<HubProvenanceExtra>(`/api/researchhub/provenance/${fileId}`),
  rawView: () => request<HubRawView>("/api/researchhub/raw-view"),
  table: (fileId: number, column: string, q: string) => {
    const search = new URLSearchParams();
    if (column) search.set("column", column);
    if (q) search.set("q", q);
    return request<HubTablePreview>(`/api/researchhub/table/${fileId}?${search.toString()}`);
  },
  tableExportUrl: (fileId: number, column: string, q: string) => {
    const search = new URLSearchParams();
    if (column) search.set("column", column);
    if (q) search.set("q", q);
    return `/api/researchhub/table/${fileId}/export?${search.toString()}`;
  },
  imageUrl: (fileId: number) => `/api/researchhub/image/${fileId}`,
  search: (q: string) => request<HubSearchResult>(`/api/researchhub/search?q=${encodeURIComponent(q)}&limit=40`),
  analyze: (fileId: number, body: { modality: string; group_column: string; use_gate: boolean }) =>
    request<HubAnalyzeResult>(`/api/researchhub/files/${fileId}/analyze`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
