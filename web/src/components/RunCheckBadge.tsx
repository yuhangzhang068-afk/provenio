/** 运行级 crosscheck 徽标（S3-W11）：在结果、运行历史与图件卡上显示核对结论。 */

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { Badge } from "./Bits";

export function runCheckLabel(status: string, verified: number, total: number): {
  text: string;
  tone: string;
} {
  if (status === "verified") return { text: `crosscheck 通过 ${verified}/${total}`, tone: "verified" };
  if (status === "mismatch") {
    return { text: `crosscheck 不一致 ${verified}/${total}`, tone: "discrepant" };
  }
  if (status === "unverifiable") return { text: `crosscheck 部分可核对 ${verified}/${total}`, tone: "draft" };
  if (status === "unavailable") return { text: "crosscheck 不可用", tone: "unverified" };
  if (status === "error") return { text: "crosscheck 出错", tone: "discrepant" };
  return { text: "crosscheck 未核对", tone: "unclaimed" };
}

export function RunCheckBadge({
  runId,
  allowCheck = false,
}: {
  runId: number | null | undefined;
  allowCheck?: boolean;
}) {
  const client = useQueryClient();
  const checks = useQuery({
    queryKey: ["run-checks"],
    queryFn: api.runChecks,
    enabled: Boolean(runId),
  });
  if (!runId) return null;
  const check = checks.data?.checks?.[String(runId)];
  const info = check
    ? runCheckLabel(check.status, check.verified, check.total)
    : { text: "crosscheck 未核对", tone: "unclaimed" };
  const title = check?.detail?.message
    ? `${check.detail.message}（${check.checked_at}）`
    : "还没有这次运行的 crosscheck 记录";
  const claims = (check?.detail?.claims ?? []) as { label?: string; verdict?: string; detail?: string }[];
  const tip = claims.length
    ? `${title}；${claims.map((c) => `${c.label ?? ""}: ${c.verdict ?? ""}`).join("；")}`
    : title;
  return (
    <span className="run-check" title={tip}>
      <Badge tone={info.tone}>{info.text}</Badge>
      {allowCheck ? (
        <button
          type="button"
          className="btn btn--sm btn--ghost"
          onClick={async () => {
            await api.runCrosscheck(runId);
            await client.invalidateQueries({ queryKey: ["run-checks"] });
          }}
        >
          重新核对
        </button>
      ) : null}
    </span>
  );
}
