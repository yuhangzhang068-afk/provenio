/** S5 接口客户端：数据登记簿、版本族、组学模态、决策账本、引用核验。 */

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let message = `请求失败（${res.status}）`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") message = body.detail;
      else if (body?.detail?.message) message = String(body.detail.message);
    } catch {
      /* 忽略非 JSON 错误体 */
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export interface RegistryOverview {
  count: number;
  items: Array<{
    id: number;
    name: string;
    batch: string;
    collected_at: string;
    samples: number;
    checksum: string;
    storage_location: string;
    storage_kind: string;
    is_offline: boolean;
    source: string;
    license: string;
    version_count: number;
  }>;
  duplicates: Array<{ sha256: string; files: Array<{ dataset_name: string; filename: string; version_no: number }> }>;
  duplicate_count: number;
  orphans: Array<{ path: string; size?: number; modified_at?: string }>;
  orphan_count: number;
  source_cards: Array<{ id: number; title: string; summary?: string; body?: string; created_at?: string }>;
}

export interface VersionFamilies {
  count: number;
  proposed_count: number;
  stale_total: number;
  items: Array<{
    name: string;
    source: string;
    state: string;
    basis: string;
    stale_numbers: number;
    final_card_id: number | null;
    suggested_card_id: number | null;
    members: Array<{
      member_type: string;
      card_id?: number;
      name?: string;
      title: string;
      kind?: string;
      status?: string;
      version_key: number;
      is_final: boolean;
      is_superseded: boolean;
    }>;
  }>;
}

export interface ModalityInfo {
  id: string;
  name: string;
  subcommand: string;
  available: boolean;
  command: string;
  reason?: string;
}

export interface DatasetProfile {
  input_path: string;
  exists: boolean;
  files: Array<{ name: string; size: number }>;
  file_count: number;
  table: { file: string; features: number; samples: number } | null;
  observations: {
    file: string;
    rows: number;
    sample_column: string;
    group_column: string;
    groups: Array<{ name: string; count: number }>;
  } | null;
  matched_samples: number;
  ready: boolean;
  issues: string[];
  warnings: string[];
  suggested_modality: string;
  group_column: string;
}

export interface PublicSample {
  available: boolean;
  path: string;
  label: string;
  note: string;
}

export interface PackageInfo {
  run_id: number;
  package_dir: string;
  file_count: number;
  files: Array<{ path: string; size: number }>;
  report_path: string;
  report_url: string;
}

export interface GateResult {
  engine: string;
  status: string;
  checks: Array<{ id: string; label: string; status: string; detail: string }>;
  issues: Array<Record<string, string>>;
  issue_count: number;
  severe_count: number;
}

export const s5api = {
  registry: () => req<RegistryOverview>("/api/registry"),
  registerBatch: (body: Record<string, unknown>) =>
    req<{ dataset: { id: number; name: string }; card_id?: number }>("/api/registry/batches", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  importPublic: (body: Record<string, unknown>) =>
    req<{ message?: string; datasets?: unknown[]; source_card?: { id: number } }>("/api/registry/import-public", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  exportTeacherSite: (project_id?: number) =>
    req<{ site_url: string; zip_url: string; figure_count: number; dataset_count: number; run_count: number }>(
      "/api/registry/teacher-site",
      { method: "POST", body: JSON.stringify({ project_id: project_id ?? null }) },
    ),
  families: () => req<VersionFamilies>("/api/versions/families"),
  markFinal: (name: string, body: { card_id?: number; asset_name?: string; basis?: string }) =>
    req<{ ok?: boolean; family?: string; stale_numbers?: number }>(
      `/api/versions/families/${encodeURIComponent(name)}/final`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  modalities: () =>
    req<{ items: ModalityInfo[]; biodataguard: { available: boolean; command: string; reason?: string } }>(
      "/api/omicsflow/modalities",
    ),
  publicSample: () => req<PublicSample>("/api/omicsflow/public-sample"),
  profileInput: (body: { input_path: string; group_column?: string }) =>
    req<DatasetProfile>("/api/omicsflow/profile", { method: "POST", body: JSON.stringify(body) }),
  packageInfo: (runId: number) =>
    req<PackageInfo>(`/api/omicsflow/runs/${runId}/package`),
  modalityRun: (body: Record<string, unknown>) =>
    req<{
      run_id: number;
      dataset_id: number;
      package: {
        package_dir?: string;
        delivery_present?: boolean;
        delivery_version?: string;
        figure_count: number;
        command?: string;
        levels: Array<{ label: string; dir?: string; files?: number }>;
        figures: Array<{
          title?: string;
          caption_zh?: string;
          how_to_read_zh?: string;
          url: string;
          png_exists?: boolean;
        }>;
        report_path?: string;
      };
      gate: GateResult | null;
      check: { status: string; verified: number; total: number };
      decision: { id: number; summary: string };
    }>("/api/omicsflow/run", { method: "POST", body: JSON.stringify(body) }),
  decisions: (run_id?: number) =>
    req<{ count: number; items: Array<{ id: number; run_id: number; kind: string; summary: string; reason: string; created_at: string }> }>(
      run_id ? `/api/decisions?run_id=${run_id}` : "/api/decisions",
    ),
  addDecision: (body: { summary: string; reason?: string; kind?: string; run_id?: number; dataset_id?: number }) =>
    req<{ id: number; summary: string }>("/api/decisions", { method: "POST", body: JSON.stringify(body) }),
  agentMcp: () => req<Record<string, unknown>>("/agent/v1/mcp.json"),
  citationRequest: (manuscriptId: number) =>
    req<{
      manuscript_id: number;
      manuscript_title: string;
      count: number;
      note: string;
      items: Array<{
        citation_id: number;
        citation_text: string;
        identifier: string;
        locator: string;
        context: string;
        candidates: Array<{ passage_id: number; paper_title: string; text: string; section?: string; page?: number }>;
      }>;
    }>(`/api/library/citations/${manuscriptId}/request`, { method: "POST" }),
  submitCitations: (manuscriptId: number, results: Array<Record<string, unknown>>) =>
    req<{ updated: number }>(`/api/library/citations/${manuscriptId}/results`, {
      method: "POST",
      body: JSON.stringify({ results }),
    }),
  citations: (manuscriptId?: number) =>
    req<{ count: number; counts: Record<string, number>; items: Array<Record<string, unknown>> }>(
      manuscriptId ? `/api/library/citations?manuscript_id=${manuscriptId}` : "/api/library/citations",
    ),
};
