/** 知识库与本地问答接口客户端。 */

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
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

export interface KnowledgeEntry {
  id: number;
  kind: string;
  title: string;
  body: string;
  tags: string;
  source_path: string;
  location: string;
  created_at: string;
  updated_at: string;
  links: Array<{ id: number; target_type: string; target_id: number; note: string }>;
}

export interface QACitation {
  entry_id: number;
  title: string;
  source_path: string;
  location: string;
  snippet: string;
  score: number;
}

export interface QAResult {
  question: string;
  mode: string;
  requested_mode: string;
  available: boolean;
  reason: string;
  answer: string;
  citations: QACitation[];
  refused: boolean;
  crosscheck: {
    checker: string;
    external_checker_available: boolean;
    external_checker_note: string;
    passed: boolean;
    citations: Array<{ entry_id: number; verbatim: boolean }>;
  };
  duration_ms: number;
}

export const knowledgeApi = {
  stats: () =>
    request<{
      entries: number;
      links: number;
      by_kind: Record<string, number>;
      tags: Array<[string, number]>;
    }>("/api/knowledge/stats"),
  list: (params: { q?: string; kind?: string; tag?: string } = {}) => {
    const search = new URLSearchParams();
    if (params.q) search.set("q", params.q);
    if (params.kind) search.set("kind", params.kind);
    if (params.tag) search.set("tag", params.tag);
    return request<{ count: number; total: number; items: KnowledgeEntry[] }>(`/api/knowledge?${search.toString()}`);
  },
  create: (body: { kind: string; title: string; body: string; tags: string; source_path?: string }) =>
    request<KnowledgeEntry>("/api/knowledge", { method: "POST", body: JSON.stringify(body) }),
  remove: (id: number) => request<{ ok: boolean }>(`/api/knowledge/${id}`, { method: "DELETE" }),
  importHub: () =>
    request<{ imported: number; skipped_existing: number; skipped_large: number; skipped_unsupported: number; considered: number }>(
      "/api/knowledge/import-hub",
      { method: "POST" },
    ),
  modes: () =>
    request<{ default: string; modes: Array<{ id: string; label: string; available: boolean; note: string }> }>("/api/qa/modes"),
  ask: (question: string, mode: string) =>
    request<QAResult>("/api/qa/ask", { method: "POST", body: JSON.stringify({ question, mode, k: 5 }) }),
  logs: () =>
    request<{ count: number; items: Array<{ id: number; question: string; mode: string; answer: string; refused: number; duration_ms: number; created_at: string }> }>(
      "/api/qa/logs",
    ),
};
