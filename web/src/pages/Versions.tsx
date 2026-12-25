/** 版本族：同一稿件/数据的多个版本，哪个是终稿、哪些被取代、依据是什么；改了终稿自动提示数字可能过期。 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import { s5api } from "../api/s5";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";

export default function VersionsPage() {
  const qc = useQueryClient();
  const families = useQuery({ queryKey: ["s5-families"], queryFn: s5api.families });
  const [basis, setBasis] = useState<Record<string, string>>({});
  const [active, setActive] = useState<Record<string, number>>({});
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const manuscripts = useQuery({ queryKey: ["manuscripts"], queryFn: api.manuscripts });
  const [diffLeft, setDiffLeft] = useState<number | null>(null);
  const [diffRight, setDiffRight] = useState<number | null>(null);
  const msList = manuscripts.data?.items ?? [];
  const effectiveLeft = diffLeft ?? msList[msList.length - 2]?.id ?? null;
  const effectiveRight = diffRight ?? msList[msList.length - 1]?.id ?? null;
  const diff = useQuery({
    queryKey: ["version-diff", effectiveLeft, effectiveRight],
    queryFn: () => api.versionDiff(effectiveLeft as number, effectiveRight as number),
    enabled: effectiveLeft !== null && effectiveRight !== null && effectiveLeft !== effectiveRight,
  });

  const mark = useMutation({
    mutationFn: (payload: { family: string; card_id?: number; asset_name?: string }) =>
      s5api.markFinal(payload.family, {
        card_id: payload.card_id,
        asset_name: payload.asset_name,
        basis: basis[payload.family] ?? "",
      }),
    onSuccess: (res, payload) => {
      setMessage(`已把「${payload.family}」的 ${payload.card_id ? `卡片 #${payload.card_id}` : payload.asset_name} 设为终稿；可能过期的数字：${res.stale_numbers ?? 0} 个`);
      setError("");
      qc.invalidateQueries({ queryKey: ["s5-families"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  if (families.isLoading) return <Loading rows={4} />;
  if (families.error) return <ErrorBox error={families.error} />;
  const data = families.data!;

  return (
    <>
      <Section title="版本族" hint="同一份稿件或数据的多个版本：看清终稿、被取代与依据">
        <div className="tiles">
          <Tile label="版本族" value={String(data.count)} delta="按标题版本号 / 资产族分组" />
          <Tile label="待确认" value={String(data.proposed_count)} delta="尚无人工终稿" />
          <Tile label="可能过期数字" value={String(data.stale_total)} delta="依赖旧终稿的稿件数字" />
          <Tile label="操作" value="Enter" delta="键盘 ↑↓ 选项，Enter 设为终稿" />
        </div>
        {message ? <div className="note" data-testid="versions-message">{message}</div> : null}
        {error ? <ErrorBox error={new Error(error)} /> : null}
      </Section>

      <Section title="稿件版本差异" hint="选两份稿件，按数字序列做行级差异；显示新增、删除、替换与统一 diff">
        {msList.length < 2 ? (
          <div className="note">至少需要两份稿件才能对比；当前稿件 {msList.length} 份。</div>
        ) : (
          <>
            <div className="toolbar" style={{ gap: 8, marginBottom: 8 }}>
              <label className="field">
                <span className="field__label">左（旧）</span>
                <select value={effectiveLeft ?? ""} onChange={(e) => setDiffLeft(Number(e.target.value))} data-testid="diff-left">
                  {msList.map((m) => <option key={m.id} value={m.id}>#{m.id} {m.title}</option>)}
                </select>
              </label>
              <label className="field">
                <span className="field__label">右（新）</span>
                <select value={effectiveRight ?? ""} onChange={(e) => setDiffRight(Number(e.target.value))} data-testid="diff-right">
                  {msList.map((m) => <option key={m.id} value={m.id}>#{m.id} {m.title}</option>)}
                </select>
              </label>
            </div>
            {effectiveLeft === effectiveRight ? <div className="note">左右选择了同一份稿件，请换一份。</div> : null}
            {diff.isLoading ? <Loading rows={2} /> : null}
            {diff.error ? <ErrorBox error={diff.error} /> : null}
            {diff.data && effectiveLeft !== effectiveRight ? (
              <div data-testid="version-diff">
                <div className="toolbar" style={{ gap: 10, marginBottom: 6 }}>
                  <Badge tone="ok">新增 {diff.data.counts.added}</Badge>
                  <Badge tone="warn">删除 {diff.data.counts.removed}</Badge>
                  <span className="note mono">{diff.data.counts.left} → {diff.data.counts.right} 个数字</span>
                </div>
                {diff.data.changes.length === 0 ? <div className="note">两份稿件的数字序列完全一致。</div> : null}
                <div className="seal-diff" style={{ maxHeight: 260, overflow: "auto" }}>
                  {diff.data.changes.map((c, i) => (
                    <div key={i} style={{ marginBottom: 6 }}>
                      <strong>{c.kind === "replace" ? "替换" : c.kind === "insert" ? "新增" : "删除"}</strong>：
                      {c.left.map((x) => x.value_text).join("、") || "—"} → {c.right.map((x) => x.value_text).join("、") || "—"}
                    </div>
                  ))}
                </div>
                {diff.data.unified ? <pre className="seal-diff" style={{ maxHeight: 260, overflow: "auto", marginTop: 8 }}>{diff.data.unified}</pre> : null}
              </div>
            ) : null}
          </>
        )}
      </Section>

      {data.items.length === 0 ? <Empty>还没有带版本号的卡片或资产族。稿件命名为「标题 V2」后会自动出现在这里。</Empty> : null}
      {data.items.map((fam) => {
        const current = active[fam.name] ?? 0;
        const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setActive({ ...active, [fam.name]: Math.min(current + 1, fam.members.length - 1) });
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setActive({ ...active, [fam.name]: Math.max(current - 1, 0) });
          } else if (event.key === "Enter") {
            event.preventDefault();
            const m = fam.members[current];
            if (!m || m.is_final) return;
            mark.mutate({ family: fam.name, card_id: m.card_id, asset_name: m.name });
          }
        };
        return (
          <Section key={fam.name} title={fam.name} hint={`${fam.state === "confirmed" ? "已确认终稿" : "待确认终稿"} · ${fam.source === "cards" ? "卡片版本族" : "资产版本族"}`}>
            <div className="card card--pad" tabIndex={0} role="listbox" aria-label={`${fam.name} 版本列表`} onKeyDown={onKeyDown} data-testid={`version-family-${fam.name}`}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                <Badge tone={fam.state === "confirmed" ? "ok" : "warn"}>{fam.state === "confirmed" ? "已确认终稿" : "待确认"}</Badge>
                {fam.stale_numbers > 0 ? <Badge tone="warn">{fam.stale_numbers} 个数字可能过期</Badge> : null}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {fam.members.map((m, idx) => (
                  <div key={`${m.card_id ?? m.name}`} className="result__head" style={{ padding: "4px 6px", borderRadius: 4, outline: idx === current ? "1px solid var(--accent)" : "none" }} onClick={() => setActive({ ...active, [fam.name]: idx })}>
                    <span className="result__title">{m.title}</span>
                    <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      {m.is_final ? <Badge tone="ok">终稿</Badge> : m.status === "superseded" ? <Badge tone="warn">已取代</Badge> : <Badge tone="info">候选</Badge>}
                      {!m.is_final ? (
                        <button className="btn btn--sm" type="button" data-testid={`mark-final-${m.card_id ?? m.name}`} disabled={mark.isPending} onClick={(e) => { e.stopPropagation(); mark.mutate({ family: fam.name, card_id: m.card_id, asset_name: m.name }); }}>设为终稿</button>
                      ) : null}
                    </span>
                  </div>
                ))}
                {fam.members.length === 0 ? <div className="note">该资产族暂无成员明细。</div> : null}
              </div>
              <label className="field" style={{ marginTop: 10 }}>
                <span className="field__label">依据（为什么选它为终稿，写入审计记录）</span>
                <input type="text" value={basis[fam.name] ?? ""} data-testid={`basis-${fam.name}`} placeholder="如：老师 12-17 邮件确认 V2 为准" onChange={(e) => setBasis({ ...basis, [fam.name]: e.target.value })} />
              </label>
              {fam.basis ? <div className="note">已记录依据：{fam.basis}</div> : null}
            </div>
          </Section>
        );
      })}
    </>
  );
}
