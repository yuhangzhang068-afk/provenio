/** 数字分栏辅助：示例路径展示、封印状态映射、同段多数字高亮。 */

import type { ReactNode } from "react";

import type { ClaimRow } from "../api/client";
import type { SealStatus } from "./SealDS";

export function displayPath(raw: string | null | undefined): string {
  if (!raw) return "—";
  const normalized = raw.replace(/\\/g, "/");
  const match = /^(?:\/private)?\/(?:tmp|var\/folders)\/[^/]+\/(?:[^/]+\/)*data\/(.+)$/.exec(
    normalized,
  );
  if (match) {
    const rest = match[1];
    return rest.startsWith("示例项目/") || rest === "示例项目" ? rest : `示例项目/${rest}`;
  }
  return raw;
}

export function claimSealStatus(claim: ClaimRow): SealStatus {
  if (claim.crosscheck_verdict === "REFUTED") return "conflict";
  if (claim.status === "stale") return "stale";
  if (claim.status === "confirmed") return "verified";
  return "unbound";
}

export function highlightLine(
  lineText: string,
  claims: ClaimRow[],
  activeId: number | null,
  onPick: (claim: ClaimRow) => void,
): ReactNode[] {
  const ordered = [...claims].sort((a, b) => a.char_start - b.char_start);
  const nodes: ReactNode[] = [];
  let cursor = 0;
  const unmatched: ClaimRow[] = [];
  for (const claim of ordered) {
    let index = lineText.indexOf(claim.value_text, cursor);
    if (index < 0) index = lineText.indexOf(claim.value_text);
    if (index < 0) {
      unmatched.push(claim);
      continue;
    }
    let end = index + claim.value_text.length;
    if (claim.unit) {
      const escaped = claim.unit.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const suffix = new RegExp(`^\\s*${escaped}`).exec(lineText.slice(end));
      if (suffix) end += suffix[0].length;
    }
    if (index > cursor) nodes.push(<span key={`text-${cursor}`}>{lineText.slice(cursor, index)}</span>);
    nodes.push(
      <button
        key={`claim-${claim.id}`}
        type="button"
        className="seal-number"
        data-testid={`seal-number-${claim.id}`}
        data-status={claimSealStatus(claim)}
        data-active={claim.id === activeId ? "true" : undefined}
        aria-label={`数字 ${claim.value_text}`}
        onClick={() => onPick(claim)}
      >
        {claim.value_text}
        {claim.unit ? ` ${claim.unit}` : ""}
      </button>,
    );
    cursor = end;
  }
  if (cursor < lineText.length) nodes.push(<span key={`text-${cursor}`}>{lineText.slice(cursor)}</span>);
  for (const claim of unmatched) {
    nodes.push(
      <button
        key={`claim-${claim.id}`}
        type="button"
        className="seal-number"
        data-testid={`seal-number-${claim.id}`}
        data-status={claimSealStatus(claim)}
        data-active={claim.id === activeId ? "true" : undefined}
        style={{ marginLeft: 4 }}
        aria-label={`数字 ${claim.value_text}`}
        onClick={() => onPick(claim)}
      >
        {claim.value_text}
        {claim.unit ? ` ${claim.unit}` : ""}
      </button>,
    );
  }
  return nodes;
}
