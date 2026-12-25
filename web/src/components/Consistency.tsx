/** 底座一致性徽标：已核对 / 已过期 / 失败，以及运行是否已自动入账。 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { Badge } from "./Bits";

type ConsistencyKind = "datasets" | "runs" | "figures" | "reports";

export function useConsistency() {
  return useQuery({
    queryKey: ["consistency-status"],
    queryFn: api.consistencyStatus,
    staleTime: 5000,
  });
}

export function ConsistencyBadge({
  kind,
  id,
  showAudit = false,
}: {
  kind: ConsistencyKind;
  id?: number | null;
  showAudit?: boolean;
}) {
  const query = useConsistency();
  if (id === null || id === undefined) return null;
  const item = query.data?.[kind]?.[String(id)];
  if (!item) return null;
  const tone =
    item.status === "verified"
      ? "verified"
      : item.status === "stale"
        ? "draft"
        : item.status === "failed"
          ? "discrepant"
          : "unclaimed";
  return (
    <span className="consistency" title={item.reason}>
      <Badge tone={tone}>{item.label}</Badge>
      {showAudit && item.audit_logged ? <Badge tone="verified">已入账</Badge> : null}
    </span>
  );
}