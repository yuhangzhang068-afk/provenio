/** 文献库：本地 PDF 登记、段落检索与阅读清单（W7；只显示档案库中真实存在的记录）。 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";

const NOTICE_LABEL: Record<string, string> = {
  retracted: "已检出撤稿通知",
  corrected: "已检出更正通知",
  concern: "已检出关注声明",
  none_found: "未检出通知",
  unchecked: "未核查通知",
};

export default function LibraryPage() {
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [pdfPath, setPdfPath] = useState("");
  const [title, setTitle] = useState("");
  const [corpus, setCorpus] = useState("private");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dedupe, setDedupe] = useState<{ duplicate_count: number; merged: number; duplicate_groups: Array<Array<{ card_id: number; title: string }>> } | null>(null);
  const [dedupeMsg, setDedupeMsg] = useState<string | null>(null);

  const summary = useQuery({ queryKey: ["library-summary"], queryFn: api.librarySummary });
  const papers = useQuery({ queryKey: ["library-papers"], queryFn: api.libraryPapers });
  const passages = useQuery({
    queryKey: ["library-passages", submittedQuery],
    queryFn: () => api.libraryPassages(submittedQuery, 20),
  });
  const reading = useQuery({ queryKey: ["library-reading"], queryFn: api.libraryReadingList });
  const importMutation = useMutation({
    mutationFn: () =>
      api.libraryImport({
        path: pdfPath.trim(),
        title: title.trim() || undefined,
        corpus,
      }),
    onSuccess: (paper) => {
      setNotice(`已登记《${paper.title}》并切分段落（编号 #${paper.card_id}）`);
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["library-summary"] });
      queryClient.invalidateQueries({ queryKey: ["library-papers"] });
      queryClient.invalidateQueries({ queryKey: ["library-passages"] });
      queryClient.invalidateQueries({ queryKey: ["library-reading"] });
    },
    onError: (err) => setError(err instanceof Error ? err.message : String(err)),
  });

  return (
    <div className="data-layout">
      <aside className="data-side">
        <Section title="文献库概况" hint="数字来自档案库当前记录">
          {summary.isLoading ? <Loading rows={3} /> : null}
          {summary.error ? <ErrorBox error={summary.error} /> : null}
          {summary.data ? (
            <>
              <div className="tiles">
                <Tile label="文献" value={summary.data.papers} delta={`段落 ${summary.data.passages}`} />
                <Tile
                  label="阅读清单"
                  value={summary.data.reading_list}
                  delta={`待核验主张 ${summary.data.unchecked_claims}`}
                />
              </div>
              <p className="note" style={{ marginTop: 8 }}>
                {summary.data.notice_flagged > 0
                  ? `${summary.data.notice_flagged} 篇检出撤稿/更正/关注声明`
                  : "暂未检出撤稿、更正或关注声明"}
              </p>
              <div className="toolbar" style={{ marginTop: 8, gap: 6 }}>
                <button
                  type="button"
                  className="btn btn--sm"
                  data-testid="library-dedupe"
                  onClick={() => {
                    void api.libraryDedupe(false).then((res) => { setDedupe(res); setDedupeMsg(res.duplicate_count ? `发现 ${res.duplicate_count} 组重复文献` : "没有重复文献"); }).catch((e: Error) => setDedupeMsg(e.message));
                  }}
                >
                  查重
                </button>
                {dedupe && dedupe.duplicate_count > 0 ? (
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    onClick={() => {
                      void api.libraryDedupe(true).then((res) => { setDedupe(res); setDedupeMsg(`已合并 ${res.merged} 条重复记录（保留较新卡片）`); queryClient.invalidateQueries({ queryKey: ["library-papers"] }); queryClient.invalidateQueries({ queryKey: ["library-summary"] }); }).catch((e: Error) => setDedupeMsg(e.message));
                    }}
                  >
                    合并重复
                  </button>
                ) : null}
              </div>
              {dedupeMsg ? <div className="note" data-testid="library-dedupe-result" style={{ marginTop: 6 }}>{dedupeMsg}</div> : null}
              {dedupe && dedupe.duplicate_count > 0 ? (
                <ul className="note" style={{ marginTop: 4 }}>
                  {dedupe.duplicate_groups.map((group, i) => (
                    <li key={i}>{group.map((g) => `#${g.card_id} ${g.title}`).join(" ＝ ")}</li>
                  ))}
                </ul>
              ) : null}
            </>
          ) : null}
        </Section>

        <Section title="登记本地 PDF" hint="只登记路径与切分段落，不改动原文件">
          <label className="field">
            <span className="field__label">PDF 绝对路径</span>
            <input
              className="input"
              type="text"
              value={pdfPath}
              placeholder="/path/to/paper.pdf"
              onChange={(e) => setPdfPath(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field__label">标题（可选，默认用文件名）</span>
            <input
              className="input"
              type="text"
              value={title}
              placeholder="例如：合成论文标题"
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field__label">语料</span>
            <select className="input" value={corpus} onChange={(e) => setCorpus(e.target.value)}>
              <option value="private">private（仅本人）</option>
              <option value="public">public（可公开）</option>
            </select>
          </label>
          <button
            type="button"
            className="btn btn--primary btn--sm"
            disabled={!pdfPath.trim() || importMutation.isPending}
            onClick={() => importMutation.mutate()}
          >
            {importMutation.isPending ? "登记中…" : "登记并切分段落"}
          </button>
        </Section>
      </aside>

      <div className="data-main">
        {notice ? (
          <div className="note" style={{ marginBottom: 12 }}>
            {notice}
          </div>
        ) : null}
        {error ? (
          <div className="confirm" style={{ marginBottom: 12 }}>
            {error}
          </div>
        ) : null}

        <Section title="段落检索" hint="输入关键词在当前文献库里按段落查找">
          <div className="toolbar" style={{ marginBottom: 10 }}>
            <input
              className="input"
              type="text"
              value={query}
              placeholder="例如：方法 或 关键词"
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") setSubmittedQuery(query.trim());
              }}
            />
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => setSubmittedQuery(query.trim())}
            >
              检索段落
            </button>
            {submittedQuery ? (
              <button
                type="button"
                className="btn btn--sm btn--ghost"
                onClick={() => {
                  setQuery("");
                  setSubmittedQuery("");
                }}
              >
                清空检索
              </button>
            ) : null}
          </div>
          {passages.isLoading ? <Loading rows={3} /> : null}
          {passages.error ? <ErrorBox error={passages.error} /> : null}
          {passages.data && passages.data.items.length === 0 ? (
            <Empty>
              {submittedQuery
                ? `没有段落在文本上匹配「${submittedQuery}」。`
                : "还没有文献段落。先在左侧登记一份本地 PDF，切分后即可按段落检索。"}
            </Empty>
          ) : null}
          {passages.data && passages.data.items.length > 0 ? (
            <div className="dataset-list">
              {passages.data.items.map((item, index) => (
                <div key={`${item.passage_id ?? index}`} className="dataset-item">
                  <span className="dataset-item__name">
                    {item.paper_title || `文献 #${item.paper_id}`}
                    {item.page ? <span className="result__kind"> · 第 {item.page} 页</span> : null}
                  </span>
                  <span className="dataset-item__meta">
                    {item.snippet || (item.text || "").slice(0, 140)}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
        </Section>

        <Section title="文献列表" hint={`共 ${papers.data?.count ?? 0} 篇`}>
          {papers.isLoading ? <Loading rows={3} /> : null}
          {papers.error ? <ErrorBox error={papers.error} /> : null}
          {papers.data && papers.data.items.length === 0 ? (
            <Empty>文献库还是空的。登记一份本地 PDF 后会出现在这里。</Empty>
          ) : null}
          {papers.data && papers.data.items.length > 0 ? (
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th>标题</th>
                    <th>DOI</th>
                    <th>年份</th>
                    <th>语料</th>
                    <th>通知核查</th>
                  </tr>
                </thead>
                <tbody>
                  {papers.data.items.map((paper) => (
                    <tr key={paper.card_id}>
                      <td>
                        #{paper.card_id} {paper.title}
                      </td>
                      <td className="mono">{paper.doi || "—"}</td>
                      <td className="num">{paper.year ?? "—"}</td>
                      <td>{paper.corpus}</td>
                      <td>
                        <Badge
                          tone={
                            ["retracted", "corrected", "concern"].includes(paper.notice_status)
                              ? "discrepant"
                              : "unclaimed"
                          }
                        >
                          {NOTICE_LABEL[paper.notice_status] ?? paper.notice_status}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Section>

        {reading.data && reading.data.items.length > 0 ? (
          <Section title="阅读清单" hint={`共 ${reading.data.count} 篇`}>
            <div className="dataset-list">
              {reading.data.items.slice(0, 20).map((row) => (
                <div key={String(row.card_id)} className="dataset-item">
                  <span className="dataset-item__name">{String(row.title ?? "")}</span>
                  <span className="dataset-item__meta">
                    {String(row.priority ?? "")} · {String(row.topic ?? "")} ·{" "}
                    {String(row.notice_text ?? row.corpus ?? "")}
                  </span>
                </div>
              ))}
            </div>
          </Section>
        ) : null}
      </div>
    </div>
  );
}