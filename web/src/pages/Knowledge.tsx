/** 知识库（V2.1）：本地条目、标签、双向链接（条目 ↔ 数据/图/章节），从台账只读导入文本资料。 */

import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { knowledgeApi } from "../api/knowledge";
import { ErrorBox, Loading } from "../components/Bits";

const KINDS: Record<string, string> = {
  note: "笔记",
  literature: "文献",
  sop: "方案/SOP",
  paper: "论文/章节",
  qa: "问答记录",
  memo: "项目备忘",
};

export default function KnowledgePage() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [tag, setTag] = useState("");
  const [kind, setKind] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [tags, setTags] = useState("");
  const [formKind, setFormKind] = useState("note");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const stats = useQuery({ queryKey: ["knowledge", "stats"], queryFn: knowledgeApi.stats });
  const entries = useQuery({
    queryKey: ["knowledge", "list", q, tag, kind],
    queryFn: () => knowledgeApi.list({ q, tag, kind }),
  });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["knowledge"] });
  };
  const create = useMutation({
    mutationFn: () => knowledgeApi.create({ kind: formKind, title: title.trim(), body: body.trim(), tags: tags.trim() }),
    onSuccess: (entry) => {
      setNotice(`已创建条目「${entry.title}」`);
      setError("");
      setTitle("");
      setBody("");
      setTags("");
      refresh();
    },
    onError: (err) => setError(err instanceof Error ? err.message : String(err)),
  });
  const importHub = useMutation({
    mutationFn: knowledgeApi.importHub,
    onSuccess: (res) => {
      setNotice(`导入 ${res.imported} 条（已存在跳过 ${res.skipped_existing}，超大跳过 ${res.skipped_large}，解析失败 ${res.skipped_unsupported}）`);
      refresh();
    },
    onError: (err) => setError(err instanceof Error ? err.message : String(err)),
  });
  const remove = useMutation({
    mutationFn: (id: number) => knowledgeApi.remove(id),
    onSuccess: refresh,
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!title.trim() || !body.trim()) {
      setError("标题与正文不能为空");
      return;
    }
    create.mutate();
  };

  return (
    <div className="hub knowledge">
      <div className="hub__head">
        <div>
          <div className="hub__eyebrow mono">LOCAL KNOWLEDGE · 本机知识库</div>
          <h1 className="hub__title">知识库</h1>
          <p className="hub__sub">文献、方案 SOP、笔记、问答记录、论文各章与项目备忘；条目标签与双向链接（知识条目 ↔ 数据 ↔ 图 ↔ 章节）。内容只存本机 registry.db。</p>
        </div>
        <div className="hub__scan">
          <div className="hub__scan-actions">
            <button type="button" className="btn btn--sm" disabled={importHub.isPending} onClick={() => importHub.mutate()}>
              {importHub.isPending ? "正在只读导入…" : "从台账导入文本资料"}
            </button>
            <a className="btn btn--sm btn--ghost" href="#/qa">
              去本地问答
            </a>
          </div>
          {stats.data ? (
            <div className="note">
              {stats.data.entries} 条 · {stats.data.links} 个链接 · 标签 {stats.data.tags.length} 个
            </div>
          ) : null}
        </div>
      </div>

      {notice ? <p className="note" role="status">{notice}</p> : null}
      {error ? <p className="hub__error" role="alert">{error}</p> : null}

      <form className="hub__latest" onSubmit={submit}>
        <label className="note" htmlFor="kb-title">标题</label>
        <input id="kb-title" className="hub__input" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="例如：N-69 称重 SOP" />
        <select className="hub-select" aria-label="条目类型" value={formKind} onChange={(event) => setFormKind(event.target.value)}>
          {Object.entries(KINDS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        <input className="hub__input hub__input--sm" aria-label="标签" value={tags} onChange={(event) => setTags(event.target.value)} placeholder="标签（逗号分隔）" />
        <textarea className="hub__textarea" aria-label="正文" value={body} onChange={(event) => setBody(event.target.value)} placeholder="条目正文（本机保存，不联网）" rows={2} />
        <button className="btn btn--sm btn--primary" type="submit" disabled={create.isPending}>
          新建条目
        </button>
      </form>

      <div className="hub-pane__bar hub-pane__bar--wrap">
        <input className="hub__input" aria-label="筛选知识条目" value={q} onChange={(event) => setQ(event.target.value)} placeholder="按标题 / 正文 / 标签 / 来源路径筛选" />
        <button type="button" className={`hub-chip${kind === "" ? " is-active" : ""}`} onClick={() => setKind("")}>全部类型</button>
        {Object.entries(KINDS).map(([key, label]) => (
          <button key={key} type="button" className={`hub-chip${kind === key ? " is-active" : ""}`} onClick={() => setKind(key)}>
            {label}
          </button>
        ))}
        {(stats.data?.tags ?? []).slice(0, 12).map(([name, count]) => (
          <button key={name} type="button" className={`hub-chip${tag === name ? " is-active" : ""}`} onClick={() => setTag(tag === name ? "" : name)}>
            #{name} ({count})
          </button>
        ))}
      </div>

      {entries.isLoading ? <Loading rows={4} /> : null}
      {entries.isError ? <ErrorBox error={entries.error} /> : null}
      <div className="hub-findings">
        {(entries.data?.items ?? []).map((item) => (
          <div key={item.id} className="hub-finding">
            <div className="hub-finding__head">
              <span className="hub-tag">{KINDS[item.kind] || item.kind}</span>
              <strong>{item.title}</strong>
              {item.source_path ? <span className="mono note">{item.source_path}</span> : null}
              {item.tags
                ? item.tags.split(",").map((t) => (
                    <span key={t} className="hub-tag">#{t}</span>
                  ))
                : null}
              <button type="button" className="btn btn--sm btn--ghost" onClick={() => remove.mutate(item.id)}>
                删除
              </button>
            </div>
            <details>
              <summary className="note">正文与链接（{item.links.length} 个链接 · {item.body.length} 字）</summary>
              <div className="note hub-prov__meta">
                {item.links.length === 0
                  ? "暂无双向链接"
                  : item.links.map((link) => (
                      <span key={link.id} className="hub-tag">
                        {link.target_type} #{link.target_id}
                      </span>
                    ))}
              </div>
              <pre className="hub-kb-body">{item.body.slice(0, 1600)}</pre>
            </details>
          </div>
        ))}
        {entries.data && entries.data.items.length === 0 ? (
          <p className="note">还没有条目。可以新建，或点右上角「从台账导入文本资料」（笔记/文献/稿件里的 md/txt/docx/pdf）。</p>
        ) : null}
      </div>
    </div>
  );
}
