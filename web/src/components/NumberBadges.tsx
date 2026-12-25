import type { ClaimRow } from "../api/client";
import { Badge } from "./Bits";

export const KIND_LABEL: Record<string, string> = {
  p_value: "p 值",
  percentage: "百分比",
  effect_size: "效应量",
  sample_size: "样本量",
  number: "数值",
};

export const MATCH_LABEL: Record<string, string> = {
  unique: "唯一匹配",
  ambiguous: "多候选",
  no_source: "无候选来源",
};

export const EVENT_LABEL: Record<string, string> = {
  extract: "抽取",
  confirm: "确认来源",
  unbind: "解除绑定",
  stale: "标为过期",
  recovered: "恢复",
  crosscheck: "crosscheck 核对",
};


export default function StatusBadges({ claim }: { claim: ClaimRow }) {
  return (
    <span style={{ display: "inline-flex", gap: 6, flexWrap: "wrap" }}>
      {claim.status === "confirmed" ? <Badge tone="verified">已确认</Badge> : null}
      {claim.status === "unbound" ? <Badge tone="unclaimed">待确认</Badge> : null}
      {claim.status === "stale" ? <Badge tone="draft">已过期</Badge> : null}
      {claim.crosscheck_verdict === "VERIFIED" ? <Badge tone="verified">crosscheck 通过</Badge> : null}
      {claim.crosscheck_verdict === "REFUTED" ? (
        <Badge tone="discrepant">不一致</Badge>
      ) : null}
      {claim.crosscheck_verdict &&
      claim.crosscheck_verdict !== "VERIFIED" &&
      claim.crosscheck_verdict !== "REFUTED" ? (
        <Badge tone="unclaimed">{claim.crosscheck_verdict}</Badge>
      ) : null}
    </span>
  );
}

