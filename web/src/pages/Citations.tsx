/** 稿件引用逐条核验：抽取引用 → 匹配文献库段落 → 生成请求包 → 外部核验脚本写回结果（不内置模型调用）。 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import { s5api } from "../api/s5";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";

const VERDICT_LABEL: Record<string, string> = {
  supported: "文献支持",
  partial: "部分支持",
  unsupported: "不支持/矛盾",
  not_found: "未找到文献",
  pending: "待核验",
};

export default function CitationsPage() {
  const qc = useQueryClient();
  const manuscripts = useQuery({ queryKey: ["s5-manuscripts"], queryFn: api.manuscripts });
  const [manuscriptId, setManuscriptId] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [paste, setPaste] = useState("");
  const checks = useQuery({
    queryKey: ["s5-citations", manuscriptId],
    queryFn: () => s5api.citations(undefined),
  });
  const request = useMutation({
    mutationFn: () => s5api.citationRequest(manuscriptId as number),
    onSuccess: (res) => {
      setMessage(`已抽取 ${res.count} 条引用，请求包可供 外部核验脚本读取`);
      setError("");
      qc.invalidateQueries({ queryKey: ["s5-citations"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const submit = useMutation({
    mutationFn: () => {
      let parsed: unknown;
      try {
        parsed = JSON.parse(paste);
      } catch {
        throw new Error("结果必须是 JSON 数组或 {\"results\": [...]}");
      }
      const results = Array.isArray(parsed) ? parsed : (parsed as { results?: unknown[] }).results;
      if (!Array.isArray(results)) throw new Error("结果必须是 JSON 数组或 {\"results\": [...]}");
      return s5api.submitCitations(manuscriptId as number, results as Array<Record<string, unknown>>);
    },
    onSuccess: (res) => {
      setMessage(`已写回 ${res.updated} 条核验结果`);
      setPaste("");
      setError("");
      qc.invalidateQueries({ queryKey: ["s5-citations"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  const data = checks.data;
  return (
    <>
      <Section title="引用逐条核验" hint="文献库与研究语料是两个独立库；核验脚本由 外部提供，这里只收发接口数据">
        <div className="tiles">
          <Tile label="引用记录" value={String(data?.count ?? 0)} delta="当前档案库" />
          <Tile label="待核验" value={String(data?.counts?.pending ?? 0)} delta="等待外部脚本" />
          <Tile label="已核验" value={String(data?.counts?.checked ?? 0)} delta="结果已写回" />
          <Tile label="请求契约" value="JSON" delta="POST /request → /results" />
        </div>
        {manuscripts.data?.items?.length ? (
          <div className="panel" style={{ padding: 12, display: "flex", gap: 10, alignItems: "end", flexWrap: "wrap" }}>
            <label className="field"><span className="field__label">选择稿件</span>
              <select value={manuscriptId ?? ""} data-testid="citation-manuscript" onChange={(e) => setManuscriptId(Number(e.target.value) || null)}>
                <option value="">（请选择）</option>
                {manuscripts.data.items.map((m: { id: number; title: string }) => <option key={m.id} value={m.id}>{m.title || `稿件 #${m.id}`}</option>)}
              </select>
            </label>
            <button className="btn btn--primary" type="button" data-testid="citation-request" disabled={!manuscriptId || request.isPending} onClick={() => request.mutate()}>抽取引用并生成请求包</button>
          </div>
        ) : (
          <Empty>还没有登记稿件。在「核对 · 数字溯源」登记稿件后即可抽取引用。</Empty>
        )}
        {message ? <div className="note" data-testid="citation-message">{message}</div> : null}
        {error ? <ErrorBox error={new Error(error)} /> : null}
        {request.data ? (
          <div className="card" style={{ marginTop: 10 }}>
            <div className="section__head"><b>请求包（{request.data.count} 条引用）</b><span className="note">{request.data.note}</span></div>
            <div className="table-scroll"><table className="table">
              <thead><tr><th>#</th><th>引用</th><th>上下文</th><th>文献库候选段落</th></tr></thead>
              <tbody>
                {request.data.items.map((item) => (
                  <tr key={item.citation_id}>
                    <td>{item.citation_id}</td>
                    <td>{item.citation_text}</td>
                    <td style={{ maxWidth: 320 }}>{item.context}</td>
                    <td>{item.candidates.length ? item.candidates.map((c) => <div key={c.passage_id} className="note">#{c.passage_id} {c.paper_title}（{c.section}{c.page ? ` p.${c.page}` : ""}）</div>) : <span className="note">文献库暂无匹配段落</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            {request.data.count === 0 ? <div className="note">稿件中没有识别到 [1] 或 Author (2020) 形式的引用。</div> : null}
          </div>
        ) : null}
      </Section>

      <Section title="核验结果存储" hint="逐条核验状态来自 citation_checks 表">
        {checks.isLoading ? <Loading rows={2} /> : null}
        {checks.error ? <ErrorBox error={checks.error} /> : null}
        {data && data.items.length > 0 ? (
          <div className="card"><div className="table-scroll"><table className="table">
            <thead><tr><th>#</th><th>稿件</th><th>引用</th><th>状态</th><th>结论</th><th>时间</th></tr></thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={String(row.id)}>
                  <td>{String(row.id)}</td><td>{String(row.manuscript_id)}</td><td>{String(row.citation_text)}</td>
                  <td><Badge tone={row.status === "checked" ? "ok" : "warn"}>{String(row.status)}</Badge></td>
                  <td>{VERDICT_LABEL[String(row.verdict)] ?? String(row.verdict || "—")}</td>
                  <td>{String(row.checked_at)}</td>
                </tr>
              ))}
            </tbody>
          </table></div></div>
        ) : <Empty>还没有引用记录。</Empty>}
        {manuscriptId ? (
          <div className="card card--pad" style={{ marginTop: 10 }}>
            <b>写回外部核验结果</b>
            <div className="note">JSON 数组：[{`{"citation_id": 1, "verdict": "supported", "note": "...", "evidence_passage_ids": [3]}`}]</div>
            <textarea rows={5} style={{ width: "100%", marginTop: 6 }} data-testid="citation-results-json" value={paste} onChange={(e) => setPaste(e.target.value)} placeholder="粘贴 外部核验脚本输出" />
            <button className="btn" style={{ marginTop: 6 }} type="button" data-testid="citation-results-submit" disabled={!paste.trim() || submit.isPending} onClick={() => submit.mutate()}>写回结果</button>
          </div>
        ) : null}
      </Section>
    </>
  );
}
