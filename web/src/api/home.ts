/** 科研之家接口与桌面外壳桥接。 */

export interface HomeItem {
  id: number;
  batch: number;
  path: string;
  name: string;
  ftype: string;
  project: string;
  state: string;
  error: string;
}

export interface InputProfile {
  ready: boolean;
  issues: string[];
  table: { features: number; samples: number } | null;
  observations: { groups: { name: string; count: number }[] } | null;
}

export interface Profile {
  analysis: Record<string, number | string | null>;
  answering: Record<string, number>;
  wording: Record<string, unknown>;
  boundary: Record<string, string[]>;
  scanning: Record<string, unknown>;
  projects: Record<string, unknown>;
}

export interface ShelfEntry {
  id: number;
  name: string;
  status: string;
  error: string;
  created_at: string;
  source: string;
  input_sha256: string;
  figures: string[];
  tables: { name: string; url: string }[];
  paragraph: string;
  stale: string;
  blocked: string;
  inputs: { name: string; size_bytes: number; modified: string }[];
  outputs_recorded: number;
  params: { command?: string[] | string; extra_args?: string[]; profile_hash?: string };
}

declare global {
  interface Window {
    pywebview?: { api: { pick: (kind: string) => Promise<string[]> } };
  }
}

export async function pickPaths(kind: "files" | "folder"): Promise<string[]> {
  return (await window.pywebview?.api.pick(kind)) ?? [];
}

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const failure = (await response.json().catch(() => ({}))) as { detail?: unknown };
    const detail = failure.detail;
    throw new Error(typeof detail === "string" ? detail : `请求失败（${response.status}）`);
  }
  return (await response.json()) as T;
}

export const home = {
  items: () => call<{ items: HomeItem[]; queued: number; last_batch: number }>("/api/home/items"),
  add: (paths: string[]) =>
    call<{ added: number; already: number; unsupported: number }>("/api/home/add", "POST", { paths }),
  undo: (batch: number) => call("/api/home/undo", "POST", { batch }),
  update: (id: number, patch: { project?: string }) => call(`/api/home/items/${id}`, "PATCH", patch),
  remove: (id: number) => call(`/api/home/items/${id}`, "DELETE"),
  reveal: (id: number) => call(`/api/home/items/${id}/reveal`, "POST"),
  search: (q: string) =>
    call<{
      results: {
        item: HomeItem;
        location: string;
        snippet: string;
        versions: number;
        latest: boolean;
      }[];
      reranked: boolean;
    }>(
      `/api/home/search?q=${encodeURIComponent(q)}`,
    ),
  profile: (input_path: string) => call<InputProfile>("/api/omicsflow/profile", "POST", { input_path }),
  run: (modality: string, input_path: string) =>
    call("/api/omicsflow/run", "POST", { modality, input_path }),
  results: () => call<{ items: ShelfEntry[] }>("/api/home/results"),
  profile_read: () =>
    call<{ profile: Profile; versions: { version: number; saved_at: string }[] }>(
      "/api/home/profile",
    ),
  profile_save: (profile: Profile) => call("/api/home/profile", "PUT", { profile }),
  profile_diff: (old: number, now: number) =>
    call<{ diff: string }>(`/api/home/profile/diff?old=${old}&new=${now}`),
  profile_rollback: (version: number) => call("/api/home/profile/rollback", "POST", { version }),
  health: () => call<{ count: number; notes: { what: string; why: string }[] }>("/api/home/health"),
};
