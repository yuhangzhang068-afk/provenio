/** 本地问答（V2.1）：仅检索默认；本地小模型可选；外部/云端永久关闭；回答必须带可核对引用。 */

import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { knowledgeApi } from "../api/knowledge";
import { Empty, ErrorBox, Loading } from "../components/Bits";

export default function QAPage() {
  const qc = useQueryClient();
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState("retrieve");
  const modes = useQuery({ queryKey: ["qa", "modes"], queryFn: knowledgeApi.modes });
  const logs = useQuery({ queryKey: ["qa", "logs"], queryFn: knowledgeApi.logs });
  const ask = useMutation({
    mutationFn: () => knowledgeApi.ask(question.trim(), mode),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["qa", "logs"] });
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (question.trim()) ask.mutate();
  };
  const result = ask.data;
  return (
    <div className="hub qa">
      <div className="hub__head">
        <div>
          <div className="hub__eyebrow mono">LOCAL-FIRST QA · 本地优先问答</div>
          <h1 className="hub__title">本地问答</h1>
          <p className="hub__sub">只检索工作台内容（知识库、台账文本资料）；每句话附文件＋位置，检索不到依据就回答「资料里没有」。默认第一档零算力，外部/云端档永久关闭。</p>
        </div>
        <div className="hub__scan">
          <a className="btn btn--sm btn--ghost" href="#/knowledge">管理知识库</a>
        </div>
      </div>

      <form className="hub__latest" onSubmit={submit}>
        <input
          className="hub__input"
          aria-label="提问"
          placeholder="问点什么，例如：N-69 的样本表在哪个目录？"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
        />
        <select className="hub-select" aria-label="回答档位" value={mode} onChange={(event) => setMode(event.target.value)}>
          {(modes.data?.modes ?? [{ id: "retrieve", label: "仅检索（默认）", available: true, note: "" }]).map((item) => (
            <option key={item.id} value={item.id} disabled={!item.available}>
              {item.label}
              {item.available ? "" : "（不可用）"}
            </option>
          ))}
        </select>
        <button className="btn btn--sm btn--primary" type="submit" disabled={ask.isPending || !question.trim()}>
          {ask.isPending ? "检索中…" : "提问"}
        </button>
      </form>
      {modes.data ? (
        <div className="qa-channels">
          {modes.data.modes.map((item) => (
            <span
              key={item.id}
              className="qa-channel-pill"
              data-available={item.available ? "true" : "false"}
              data-locked={item.id === "external" ? "true" : undefined}
              title={item.note}
            >
              <span className="qa-channel-pill__dot" aria-hidden="true" />
              <strong>{item.label}</strong>
              <span className="mono">{item.available ? "可用" : item.id === "external" ? "永久关闭" : "未启用"}</span>
            </span>
          ))}
        </div>
      ) : null}

      {ask.isError ? <ErrorBox error={ask.error} /> : null}
      {result ? (
        <div className="hub-prov qa-result">
          <div className="hub-finding__head">
            <span className="hub-tag">{result.mode === "local_llm" ? "本地小模型" : "仅检索"}</span>
            {result.refused ? <span className="hub-tag">资料里没有</span> : <span className="hub-tag hub-tag--ok">有依据</span>}
            {result.available ? null : <span className="hub-tag">本档不可用</span>}
            <span className="mono note">{result.duration_ms} ms</span>
          </div>
          {result.available === false ? (
            <p className="hub__error" role="status">
              {result.reason || "本档不可用"}（未返回生成内容，未编造）
            </p>
          ) : (
            <pre className="hub-kb-body">{result.answer}</pre>
          )}
          {result.citations.length > 0 ? (
            <>
              <h3 className="hub-subtitle">引用（可核对原文 · {result.citations.length} 条）</h3>
              {result.citations.map((cite, index) => (
                <div key={`${cite.entry_id}-${index}`} className="hub-finding">
                  <div className="hub-finding__head">
                    <span className="hub-tag">[{index + 1}]</span>
                    <strong>{cite.title}</strong>
                    <span className="mono note">{cite.source_path || "知识库条目"} · {cite.location}</span>
                    <span className="mono note">得分 {cite.score}</span>
                  </div>
                  <div className="hub-finding__detail">{cite.snippet}</div>
                </div>
              ))}
            </>
          ) : null}
          {result.available ? (
            <div className="qa-crosscheck-bar">
              <span>
                防幻觉核查（agent-crosscheck）：
                <strong style={{ color: result.crosscheck.passed ? "var(--tone-verified-fg)" : "var(--tone-discrepant-fg)" }}>
                  {result.crosscheck.passed ? "通过" : "未通过"}
                </strong>
              </span>
              <span className="mono">
                {result.crosscheck.checker}
                {result.crosscheck.checker.includes("agent-crosscheck") || result.crosscheck.external_checker_available
                  ? " · 真库逐句核查"
                  : result.crosscheck.external_checker_note
                    ? ` · ${result.crosscheck.external_checker_note}`
                    : " · 本地核查"}
              </span>
            </div>
          ) : null}
        </div>
      ) : null}

      <div>
        <h2 className="hub-subtitle">最近问答（本机记录）</h2>
        {logs.isLoading ? <Loading rows={2} /> : null}
        {(logs.data?.items ?? []).map((item) => (
          <div key={item.id} className="note hub-searchrow">
            <strong>{item.question}</strong> <span className="hub-tag">{item.mode}</span>{" "}
            {item.refused ? <span className="hub-tag">资料里没有</span> : null} <span className="mono">{item.duration_ms} ms</span>
            <div>{item.answer.slice(0, 180)}</div>
          </div>
        ))}
        {logs.data && logs.data.items.length === 0 ? (
          <Empty variant="desk" title="还没有本机问答记录">
            输入任意研究目录、实验方案或样本表问题，Provenio 将只检索本机台账与知识库并逐句附可核对出处。
          </Empty>
        ) : null}
      </div>
    </div>
  );
}
