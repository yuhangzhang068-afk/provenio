/**
 * 数字溯源（PF1）：登记稿件 → 抽取数值主张并匹配结果表候选 → 人工确认来源 →
 * 点开任一数字看到来源表 / 单元格 / 脚本 / 输入数据 → 上游改动即标过期 →
 * 调用 agent-crosscheck 核对稿件数字与来源单元格是否一致。
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import BatchClaimActions from "../components/BatchClaimActions";
import ReviewResultCard from "../components/ReviewResultCard";
import type { ClaimRow, ManuscriptDetail } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";
import { claimSealStatus, displayPath, highlightLine } from "../components/NumberText";
import StatusBadges, { EVENT_LABEL, KIND_LABEL, MATCH_LABEL } from "../components/NumberBadges";
import { navigate, useHashQuery } from "../router";
import { dispatchSealFocus, SealChip } from "../components/SealDS";

type Filter = "all" | "unbound" | "confirmed" | "stale" | "mismatch";

const FILTER_LABEL: Record<Filter, string> = {
  all: "全部",
  unbound: "待确认",
  confirmed: "已确认",
  stale: "已过期",
  mismatch: "不一致",
};

function numOrNull(raw: string | null): number | null {
  if (!raw) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

function pct(value: number): string {
  return `${(value * 100).toFixed(0)}%`;
}

function focusClaim(claim: ClaimRow, manuscript: ManuscriptDetail) {
  const status = claimSealStatus(claim);
  dispatchSealFocus({
    title: `${manuscript.title} · 第 ${claim.line} 行`,
    value: `${claim.value_text}${claim.unit ? ` ${claim.unit}` : ""}`,
    status,
    code: claim.source_cell ? `${claim.source_path ?? "t"}:${claim.source_cell}` : String(claim.id).padStart(6, "0"),
    steps: [
      { label: "稿件数字", detail: `第 ${claim.line} 行 · ${KIND_LABEL[claim.kind] ?? claim.kind} · ${claim.status}`, active: true },
      {
        label: "表单元格",
        detail: claim.source_path
          ? `${claim.source_path} ${claim.source_sheet ? `· ${claim.source_sheet}` : ""} ${claim.source_cell ?? ""} = ${claim.source_value ?? "—"}`
          : "尚未绑定来源表（候选 " + claim.candidate_total + " 个）",
      },
      { label: "交叉核对", detail: `crosscheck: ${claim.crosscheck_verdict ?? "未运行"}` },
      { label: "账本", detail: claim.stale_reason || "确认与过期事件记入账本", href: "/ledger" },
      { label: "数据与运行", detail: "上游数据批次与运行记录", href: "/registry" },
    ],
  });
}

export default function NumbersPage() {
  const query = useHashQuery();
  const qs = query.toString();
  const client = useQueryClient();

  const [selectedId, setSelectedId] = useState<number | null>(() =>
    numOrNull(query.get("manuscript")),
  );
  const [activeClaimId, setActiveClaimId] = useState<number | null>(() =>
    numOrNull(query.get("claim")),
  );
  const [filter, setFilter] = useState<Filter>("all");
  const [notice, setNotice] = useState<string | null>(null);
  const [checkedClaims, setCheckedClaims] = useState<number[]>([]);
  const [actionError, setActionError] = useState<unknown>(null);

  // 从「待处理」页点进来时，跟随哈希里的稿件与数字主张编号。
  useEffect(() => {
    const m = numOrNull(new URLSearchParams(qs).get("manuscript"));
    const c = numOrNull(new URLSearchParams(qs).get("claim"));
    if (m !== null) setSelectedId(m);
    if (c !== null) {
      setActiveClaimId(c);
      setFilter("all");
    }
  }, [qs]);

  const list = useQuery({ queryKey: ["manuscripts"], queryFn: api.manuscripts });
  const detail = useQuery({
    queryKey: ["manuscript", selectedId],
    queryFn: () => api.manuscript(selectedId as number),
    enabled: selectedId !== null,
  });
  const activeClaim = detail.data?.claims.find((claim) => claim.id === activeClaimId) ?? null;
  const provenance = useQuery({
    queryKey: ["claim", selectedId, activeClaimId],
    queryFn: () => api.claimProvenance(selectedId as number, activeClaimId as number),
    enabled: selectedId !== null && activeClaimId !== null,
  });

  useEffect(() => {
    if (selectedId === null && list.data && list.data.items.length > 0) {
      setSelectedId(list.data.items[0].id);
    }
  }, [list.data, selectedId]);

  // 右栏证据梯默认展开第一个数字，而不是空着。
  useEffect(() => {
    if (!detail.data) return;
    const all = detail.data.claims;
    if (all.length === 0) return;
    setActiveClaimId((current) =>
      current !== null && all.some((claim) => claim.id === current) ? current : all[0].id,
    );
  }, [detail.data]);

  const refreshAll = () => {
    void client.invalidateQueries({ queryKey: ["manuscripts"] });
    void client.invalidateQueries({ queryKey: ["manuscript"] });
    void client.invalidateQueries({ queryKey: ["claim"] });
    void client.invalidateQueries({ queryKey: ["pending"] });
    void client.invalidateQueries({ queryKey: ["jobs"] });
  };

  const run = <T,>(
    action: () => Promise<T>,
    describe: (result: T) => string,
  ) => {
    setActionError(null);
    return action()
      .then((result) => {
        setNotice(describe(result));
        refreshAll();
        return result;
      })
      .catch((error: unknown) => {
        setActionError(error);
        return undefined;
      });
  };

  const register = useMutation({
    mutationFn: api.registerManuscript,
    onSuccess: (data) => {
      setSelectedId(data.id);
      setActiveClaimId(null);
      review.reset();
      setNotice(
        `已登记「${data.title}」：抽到 ${data.counts.total} 个数字主张，` +
          `其中 ${data.counts.unique} 个唯一匹配、${data.counts.ambiguous} 个多候选、` +
          `${data.counts.no_source} 个无候选来源。`,
      );
      refreshAll();
    },
  });

  const staleCheck = useMutation({
    mutationFn: (id: number) => api.checkStaleness(id),
    onSuccess: (result) => {
      setNotice(
        result.stale_count > 0
          ? `发现 ${result.stale_count} 个数字的来源文件已变化，已标为过期。`
          : "没有发现过期数字：已确认来源的文件指纹都没变。",
      );
      refreshAll();
    },
    onError: (error) => setActionError(error),
  });

  const review = useMutation({
    mutationFn: (id: number) => api.reviewManuscript(id),
    onSuccess: (result) => {
      setNotice(
        `已生成核对报告与审计包：必改 ${result.required_count} 项，提示 ${result.warning_count} 项，` +
          `crosscheck ${result.crosscheck.status}。`,
      );
      refreshAll();
    },
    onError: (error) => setActionError(error),
  });

  const crosscheck = useMutation({
    mutationFn: (id: number) => api.crosscheckManuscript(id),
    onSuccess: (result) => {
      const s = result.summary;
      setNotice(
        `crosscheck 核对了 ${result.checked} 条已确认数字：通过 ${s.verified ?? 0}，` +
          `不一致 ${s.refuted ?? 0}，无法判定 ${s.unverifiable ?? 0}，无效 ${s.invalid ?? 0}。`,
      );
      refreshAll();
    },
    onError: (error) => setActionError(error),
  });

  const claims = detail.data?.claims ?? [];
  const visible = claims.filter((claim) => {
    if (filter === "all") return true;
    if (filter === "unbound") return claim.status === "unbound";
    if (filter === "confirmed") return claim.status === "confirmed";
    if (filter === "stale") return claim.status === "stale";
    return claim.crosscheck_verdict === "REFUTED";
  });

  const pendingIds = visible.filter((c) => c.status === "unbound").map((c) => c.id);

  return (
    <>
      <Section
        title="数字溯源"
        hint="登记稿件与结果表目录后，点开稿件里任何一个数字，看到它来自哪张表、哪个单元格、哪个脚本和哪份输入数据"
      >
        <div className="card card--pad">
          <form
            className="inline-form"
            onSubmit={(event) => {
              event.preventDefault();
              const form = new FormData(event.currentTarget);
              register.mutate({
                path: String(form.get("path") ?? "").trim(),
                tables_dir: String(form.get("tables_dir") ?? "").trim(),
                title: String(form.get("title") ?? "").trim() || null,
              });
            }}
          >
            <label>
              稿件文件路径（.md / .txt / .docx）
              <input name="path" type="text" required placeholder="稿件文件的本机路径" />
            </label>
            <label>
              结果表目录（.csv / .xlsx）
              <input name="tables_dir" type="text" required placeholder="结果表所在目录" />
            </label>
            <label>
              标题（可留空）
              <input name="title" type="text" placeholder="默认用文件名" />
            </label>
            <button className="btn btn--primary" type="submit" disabled={register.isPending}>
              {register.isPending ? "抽取中…" : "登记并抽取"}
            </button>
          </form>
          {register.error ? <ErrorBox error={register.error} /> : null}
        </div>

        {list.data && list.data.count > 0 ? (
          <div className="chips" style={{ marginTop: 12 }}>
            {list.data.items.map((item) => (
              <button
                key={item.id}
                className="chip"
                type="button"
                aria-pressed={item.id === selectedId}
                onClick={() => {
                  setSelectedId(item.id);
                  setActiveClaimId(null);
                  review.reset();
                  setNotice(null);
                }}
              >
                {item.title}（{item.counts.total} 个数字）
              </button>
            ))}
          </div>
        ) : null}
      </Section>

      {list.isLoading ? <Loading rows={3} /> : null}
      {list.error ? <ErrorBox error={list.error} /> : null}

      {list.data && list.data.count === 0 ? (
        <Empty>
          还没有登记稿件。填上方两个路径后点「登记并抽取」：系统会从稿件里抽出数字主张，并在结果表目录里找候选单元格。
        </Empty>
      ) : null}

      {notice ? (
        <div className="note" style={{ marginBottom: 12 }}>
          {notice}
        </div>
      ) : null}
      {actionError ? <ErrorBox error={actionError} /> : null}

      {selectedId !== null && detail.data ? (
        <>
          <Section
            title={detail.data.title}
            hint={<span className="mono">{displayPath(detail.data.path)}</span>}
          >
            <div className="toolbar" style={{ marginBottom: 12 }}>
              <button
                className="btn btn--sm"
                type="button"
                disabled={staleCheck.isPending}
                onClick={() => staleCheck.mutate(detail.data.id)}
              >
                {staleCheck.isPending ? "检查中…" : "检查过期"}
              </button>
              <button
                className="btn btn--sm btn--primary"
                type="button"
                data-testid="review-manuscript"
                disabled={review.isPending}
                onClick={() => review.mutate(detail.data.id)}
              >
                {review.isPending ? "核对与打包中…" : "一键核对并导出审计包"}
              </button>
              <button
                className="btn btn--sm"
                type="button"
                disabled={crosscheck.isPending}
                onClick={() => crosscheck.mutate(detail.data.id)}
              >
                {crosscheck.isPending ? "crosscheck 核对中…" : "用 crosscheck 核对"}
              </button>
              <BatchClaimActions claimIds={checkedClaims}
                onConfirm={() => { void run(() => api.batchConfirmClaims(detail.data.id, checkedClaims), (r) => `批量确认 ${r.confirmed_count} 个数字` + (r.skipped.length ? `，跳过 ${r.skipped.length} 个` : "")).then(() => setCheckedClaims([])); }}
                onUndo={() => { void api.historyUndo().then((r) => { setNotice(`已撤销：${r.label}`); refreshAll(); }).catch(setActionError); }}
                onRedo={() => { void api.historyRedo().then((r) => { setNotice(`已重做：${r.label}`); refreshAll(); }).catch(setActionError); }} />
              <span className="note" style={{ marginLeft: 4 }}>
                结果表目录：{displayPath(detail.data.tables_dir)}
              </span>
            </div>
            {review.data && review.data.manuscript_id === detail.data.id ? (
              <ReviewResultCard report={review.data} manuscriptId={detail.data.id} />
            ) : null}

            <div className="tiles">
              <Tile
                label="数字主张"
                value={detail.data.counts.total}
                delta={`${detail.data.counts.with_candidate} 个找到候选来源（${pct(
                  detail.data.counts.candidate_coverage,
                )}）`}
              />
              <Tile
                label="唯一匹配"
                value={detail.data.counts.unique}
                delta={`占全部数字 ${pct(detail.data.counts.unique_rate)}`}
              />
              <Tile
                label="当前有效确认"
                value={detail.data.counts.confirmed}
                delta={`待确认 ${detail.data.counts.unbound} 个 · 已过期 ${detail.data.counts.stale} 个`}
              />
              <Tile
                label="过期与不一致"
                value={detail.data.counts.stale}
                delta={`crosscheck 不一致 ${detail.data.counts.mismatch} 个`}
              />
            </div>
          </Section>

          <Section title="分栏对读" hint="点左侧数字，整页沿溯源链点亮，右侧证据梯展开；Esc 还原">
            <div className="seal-split" data-testid="seal-split">
              <div className="seal-split__manuscript">
                {visible.length === 0 ? (
                  <span className="note">当前筛选下没有数字摘录。</span>
                ) : (
                  Array.from(
                    visible.reduce((acc, claim) => {
                      const list = acc.get(claim.line) ?? [];
                      list.push(claim);
                      acc.set(claim.line, list);
                      return acc;
                    }, new Map<number, ClaimRow[]>()),
                  ).map(([line, lineClaims]) => {
                    const lineText = (lineClaims[0].line_text || "").trim() || lineClaims[0].context;
                    return (
                      <p key={line} style={{ margin: "0 0 14px" }}>
                        <span className="mono" style={{ fontSize: 10, color: "var(--text-tertiary)" }}>
                          L{line}
                        </span>{" "}
                        {highlightLine(lineText, lineClaims, activeClaimId, (claim) => {
                          setActiveClaimId(claim.id);
                          focusClaim(claim, detail.data);
                        })}
                      </p>
                    );
                  })
                )}
              </div>
              <div className="seal-split__evidence">
                <div className="insp-label">证据梯 · EVIDENCE</div>
                {activeClaim ? (
                  <>
                    <div className="mono" style={{ fontSize: 24, margin: "6px 0" }}>
                      {activeClaim.value_text}
                    </div>
                    <div className="note">{activeClaim.context}</div>
                    <ol className="seal-evidence-ladder">
                      <li className={activeClaim.source_path ? "is-active" : undefined}>
                        表单元格：{activeClaim.source_path ?? "未绑定"} {activeClaim.source_cell ?? ""}
                      </li>
                      <li>候选来源：{activeClaim.candidate_total} 个</li>
                      <li>交叉核对：{activeClaim.crosscheck_verdict ?? "未运行"}</li>
                      <li>
                        状态：
                        <SealChip code={String(activeClaim.id).padStart(6, "0")} status={claimSealStatus(activeClaim)} />
                      </li>
                    </ol>
                  </>
                ) : (
                  <span className="note">点左侧任一数字查看证据梯。</span>
                )}
              </div>
            </div>
          </Section>

          <Section title="稿件数字清单" hint="点任意一行查看或确认它的来源">
            <div className="chips" style={{ marginBottom: 12 }}>
              {(Object.keys(FILTER_LABEL) as Filter[]).map((key) => (
                <button
                  key={key}
                  className="chip"
                  type="button"
                  aria-pressed={filter === key}
                  onClick={() => setFilter(key)}
                >
                  {FILTER_LABEL[key]}
                </button>
              ))}
            </div>

            <div className="split">
              <div>
                {visible.length === 0 ? (
                  <Empty>当前筛选下没有数字。</Empty>
                ) : (
                  <div className="table-scroll"><table className="table">
                    <thead>
                      <tr>
                        <th>
                          <input type="checkbox" aria-label="全选未确认数字"
                            checked={pendingIds.length > 0 && checkedClaims.length === pendingIds.length}
                            onChange={(e) => setCheckedClaims(e.target.checked ? pendingIds : [])} />
                        </th>
                        <th>行</th>
                        <th>稿件数字</th>
                        <th>类型</th>
                        <th>候选</th>
                        <th>状态</th>
                        <th>稿件上下文</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visible.map((claim) => (
                        <tr
                          key={claim.id}
                          className="claimrow"
                          data-active={claim.id === activeClaimId}
                          onClick={() => setActiveClaimId(claim.id)}
                        >
                          <td onClick={(e) => e.stopPropagation()}>
                            <input type="checkbox" aria-label={`选择数字 ${claim.value_text}`} disabled={claim.status === "confirmed"}
                              checked={checkedClaims.includes(claim.id)}
                              onChange={(e) => setCheckedClaims((prev) => (e.target.checked ? [...prev, claim.id] : prev.filter((id) => id !== claim.id)))} />
                          </td>
                          <td className="num">L{claim.line}</td>
                          <td className="num">
                            <strong>{claim.value_text}</strong>
                            {claim.unit ? <span className="result__kind"> {claim.unit}</span> : null}
                          </td>
                          <td><span className="result__kind">{KIND_LABEL[claim.kind] ?? claim.kind}</span></td>
                          <td>
                            <span className="result__kind">
                              {MATCH_LABEL[claim.match_status] ?? claim.match_status}
                              {claim.match_status === "ambiguous" ? `（${claim.candidate_total}）` : ""}
                            </span>
                          </td>
                          <td><StatusBadges claim={claim} /></td>
                          <td className="result__snippet">{claim.context}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table></div>
                )}
              </div>

              <div>
                {activeClaim === null ? (
                  <Empty>点左侧任一数字，这里会显示它的来源、文件指纹和账本记录。</Empty>
                ) : (
                  <ClaimPanel
                    key={activeClaim.id}
                    manuscript={detail.data}
                    claim={activeClaim}
                    full={provenance.data ?? null}
                    run={run}
                    onChanged={refreshAll}
                  />
                )}
              </div>
            </div>
          </Section>
        </>
      ) : null}

      {detail.isLoading ? <Loading rows={3} /> : null}
      {detail.error ? <ErrorBox error={detail.error} /> : null}

      <div style={{ marginTop: 16 }}>
        <button className="btn btn--ghost btn--sm" type="button" onClick={() => navigate("/check/todo")}>
          去看待处理清单
        </button>
      </div>
    </>
  );
}

function ClaimPanel({
  manuscript,
  claim,
  full,
  run,
  onChanged,
}: {
  manuscript: ManuscriptDetail;
  claim: ClaimRow;
  full: ClaimRow | null;
  run: <T>(action: () => Promise<T>, describe: (result: T) => string) => Promise<T | undefined>;
  onChanged: () => void;
}) {
  const [candidateIndex, setCandidateIndex] = useState(0);
  const [scriptPath, setScriptPath] = useState("");
  const [inputPaths, setInputPaths] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const candidates = claim.candidates ?? [];
  const candidate = candidates[candidateIndex] ?? candidates[0] ?? null;
  const context = candidate ? manuscript.table_context?.[candidate.table_path] : undefined;
  const scripts = context?.scripts ?? [];
  const inputs = context?.inputs ?? [];
  const files = full?.files ?? [];
  const events = full?.events ?? [];

  const confirm = () => {
    if (!candidate) return;
    setBusy(true);
    void run(
      () =>
        api.confirmClaim(claim.manuscript_id, claim.id, {
          table_path: candidate.table_path,
          sheet: candidate.sheet,
          cell: candidate.cell,
          script_path: scriptPath || null,
          input_paths: inputPaths,
        }),
      (updated) =>
        `已确认 ${claim.value_text} 的来源：${updated.source_path ?? ""} ${
          updated.source_cell ?? ""
        } = ${updated.source_value ?? ""}`,
    ).finally(() => {
      setBusy(false);
      onChanged();
    });
  };

  const unbind = () => {
    setBusy(true);
    void run(
      () => api.unbindClaim(claim.manuscript_id, claim.id),
      () => `已解除 ${claim.value_text} 的来源绑定，它回到待确认。`,
    ).finally(() => {
      setBusy(false);
      onChanged();
    });
  };

  return (
    <div className="panel">
      <div className="panel__head">
        <span className="panel__number">{claim.value_text}</span>
        {claim.unit ? <span className="result__kind">{claim.unit}</span> : null}
        <span className="result__kind">{KIND_LABEL[claim.kind] ?? claim.kind}</span>
        <span className="result__kind">第 {claim.line} 行</span>
        <StatusBadges claim={claim} />
      </div>

      <div className="note">{claim.context}</div>

      {claim.stale_reason ? (
        <div className="confirm" role="alert">
          <div className="confirm__body">
            <div className="confirm__title">这个数字已过期</div>
            <p className="confirm__text">{claim.stale_reason}</p>
          </div>
        </div>
      ) : null}

      {claim.status === "unbound" ? (
        <>
          <div className="section__title" style={{ fontSize: "var(--fs-md)" }}>
            选择来源单元格
          </div>
          {candidates.length === 0 ? (
            <Empty>
              结果表目录里没找到与 {claim.value_text} 匹配的单元格。检查结果表目录是否包含对应的
              csv / xlsx，或重新登记稿件。
            </Empty>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {candidates.map((item, index) => (
                <label key={`${item.table_path}|${item.sheet ?? ""}|${item.cell}`} className="candidate" data-checked={index === candidateIndex}>
                  <input
                    type="radio"
                    name={`candidate-${claim.id}`}
                    checked={index === candidateIndex}
                    onChange={() => setCandidateIndex(index)}
                  />
                  <span>
                    <span className="mono">
                      {item.table_path}
                      {item.sheet ? ` · ${item.sheet}` : ""} · {item.cell}
                    </span>
                    <br />
                    <span>单元格值 {item.value_text}</span>
                  </span>
                </label>
              ))}
            </div>
          )}

          {candidate ? (
            <>
              <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: "var(--fs-sm)" }}>
                生成这张表的脚本（可选）
                <select value={scriptPath} onChange={(event) => setScriptPath(event.target.value)}>
                  <option value="">（不关联脚本）</option>
                  {scripts.map((item) => (
                    <option key={item} value={item}>
                      {item}
                    </option>
                  ))}
                </select>
              </label>

              {inputs.length > 0 ? (
                <div style={{ fontSize: "var(--fs-sm)" }}>
                  <div style={{ marginBottom: 4 }}>输入数据（可多选）</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    {inputs.map((item) => (
                      <label key={item} style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        <input
                          type="checkbox"
                          checked={inputPaths.includes(item)}
                          onChange={(event) =>
                            setInputPaths((prev) =>
                              event.target.checked
                                ? [...prev, item]
                                : prev.filter((value) => value !== item),
                            )
                          }
                        />
                        <span className="mono">{item}</span>
                      </label>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="toolbar">
                <button
                  className="btn btn--primary btn--sm"
                  type="button"
                  disabled={busy}
                  onClick={confirm}
                >
                  确认绑定
                </button>
              </div>
            </>
          ) : null}
        </>
      ) : (
        <>
          <div className="section__title" style={{ fontSize: "var(--fs-md)" }}>
            来源
          </div>
          <dl className="kv">
            <dt>来源表</dt>
            <dd className="mono">
              {claim.source_path ?? "—"}
              {claim.source_sheet ? ` · ${claim.source_sheet}` : ""}
            </dd>
            <dt>单元格</dt>
            <dd className="mono">
              {claim.source_cell ?? "—"} = {claim.source_value ?? "—"}
            </dd>
            <dt>脚本</dt>
            <dd className="mono">{claim.script_path ?? "未关联"}</dd>
            <dt>输入数据</dt>
            <dd className="mono">
              {claim.input_paths && claim.input_paths.length > 0
                ? claim.input_paths.join("、")
                : "未关联"}
            </dd>
            <dt>确认时间</dt>
            <dd>{claim.confirmed_at ?? "—"}</dd>
            {claim.crosscheck_verdict ? (
              <>
                <dt>crosscheck</dt>
                <dd>
                  {claim.crosscheck_verdict}
                  {claim.crosscheck_detail ? ` · ${claim.crosscheck_detail}` : ""}
                </dd>
              </>
            ) : null}
          </dl>

          {files.length > 0 ? (
            <>
              <div className="section__title" style={{ fontSize: "var(--fs-md)" }}>
                文件指纹
              </div>
              <div className="table-scroll"><table className="table">
                <thead>
                  <tr>
                    <th>角色</th>
                    <th>文件</th>
                    <th>sha256</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {files.map((file) => (
                    <tr key={`${file.role}-${file.path}`}>
                      <td>{file.role}</td>
                      <td className="mono">{displayPath(file.path)}</td>
                      <td className="mono">{file.sha256.slice(0, 12)}</td>
                      <td>
                        {file.changed ? (
                          <Badge tone="draft">已变化</Badge>
                        ) : file.exists ? (
                          <Badge tone="verified">未变</Badge>
                        ) : (
                          <Badge tone="discrepant">已不在</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            </>
          ) : null}

          <div className="toolbar">
            <button
              className="btn btn--ghost btn--sm"
              type="button"
              disabled={busy}
              onClick={unbind}
            >
              解除绑定
            </button>
          </div>
        </>
      )}

      {events.length > 0 ? (
        <>
          <div className="section__title" style={{ fontSize: "var(--fs-md)" }}>
            账本记录
          </div>
          <div className="log">
            {events.map((event) => (
              <div key={event.id} className="log__row">
                <span className="mono">{event.ts}</span>{" "}
                <span>{EVENT_LABEL[event.action] ?? event.action}</span>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}