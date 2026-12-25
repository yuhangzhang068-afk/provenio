/** 台账扩展视图：原始数据视图、图库、表格浏览器、全局三合一搜索、台账一键分析。 */

import { useState, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { hubApi, hubExtraApi, type HubFile, type HubLink } from "../../api/hub";
import { ErrorBox, Loading } from "../../components/Bits";

const DATA_CATS = ["原始数据", "处理后", "表", "分析结果"];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

export function RawDataView({ onOpenFile }: { onOpenFile: (id: number) => void }) {
  const raw = useQuery({ queryKey: ["hub", "raw"], queryFn: hubExtraApi.rawView });
  if (raw.isLoading) return <Loading rows={4} />;
  if (raw.isError) return <ErrorBox error={raw.error} />;
  const data = raw.data;
  if (!data || data.total === 0) return <p className="note">还没有分类为「原始数据」的文件。按 01_原始数据 / raw 等目录或表格规则识别。</p>;
  return (
    <div className="hub-raw">
      <p className="note">按任务号/目录分组；显示来源路径、SHA-256 校验和、同任务的处理后/表/分析结果版本，以及被哪些图件与分析运行用过。</p>
      {data.groups.map((group) => (
        <div key={group.group} className="hub-raw__group">
          <div className="hub-raw__group-head">
            <strong>{group.group}</strong>
            <span className="mono note">{group.count} 个原始文件</span>
          </div>
          {group.files.map((item) => (
            <div key={item.id} className="hub-raw__file">
              <div className="hub-raw__row">
                <button type="button" className="hub-file-btn" onClick={() => onOpenFile(item.id)}>
                  {item.name}
                </button>
                <span className="mono note">{formatBytes(item.size_bytes)}</span>
                <span className="mono note">{item.file_date || "无日期"}</span>
              </div>
              <div className="mono note">位置：{item.rel_path}</div>
              <div className="mono note">校验：{item.hash_status === "skipped_large" ? "超大文件跳过哈希" : item.sha256 ? `SHA-256 ${item.sha256}` : "未哈希"}</div>
              <div className="note">
                处理后版本：
                {item.processed.length === 0
                  ? "未发现"
                  : item.processed.map((p) => (
                      <button key={p.id} type="button" className="hub-linkbtn" onClick={() => onOpenFile(p.id)}>
                        {p.name}（{p.category}）
                      </button>
                    ))}
              </div>
              <div className="note">
                被图件引用：
                {item.used_by_figures.length === 0
                  ? "暂无"
                  : item.used_by_figures.map((f) => (
                      <button key={f.link_id} type="button" className="hub-linkbtn" onClick={() => onOpenFile(f.link_id)}>
                        {f.figure_name}
                        {f.script_name ? `（脚本 ${f.script_name}）` : ""}
                      </button>
                    ))}
              </div>
              {item.used_by_runs.length > 0 ? (
                <div className="note">
                  分析运行：
                  {item.used_by_runs.map((r) => (
                    <span key={r.run_id} className="hub-tag">
                      #{r.run_id} {r.recipe_name} · {r.status}
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function FigureGallery({ onOpenFile }: { onOpenFile: (id: number) => void }) {
  const [selected, setSelected] = useState<HubFile | null>(null);
  const figures = useQuery({
    queryKey: ["hub", "gallery"],
    queryFn: () => hubApi.files({ category: "图", limit: 120 }),
  });
  const links = useQuery({ queryKey: ["hub", "links", "gallery"], queryFn: () => hubApi.links("", 500) });
  const linkByFigure = new Map<number, HubLink>();
  for (const item of links.data?.items ?? []) linkByFigure.set(item.figure_file_id, item);
  if (figures.isLoading) return <Loading rows={4} />;
  if (figures.isError) return <ErrorBox error={figures.error} />;
  const items = figures.data?.items ?? [];
  if (items.length === 0) return <p className="note">台账里还没有图件（按图件/figures 目录或图片扩展名识别）。</p>;
  return (
    <div className="hub-gallery">
      <p className="note">缩略图墙（最多显示 120 张）。每张图显示对应数据、脚本与论文章节；点图看大图与完整来龙去脉。</p>
      <div className="hub-gallery__grid">
        {items.map((item) => {
          const link = linkByFigure.get(item.id);
          return (
            <button key={item.id} type="button" className="hub-card" onClick={() => setSelected(item)}>
              <div className="hub-card__thumb">
                <img src={hubExtraApi.imageUrl(item.id)} alt={item.name} loading="lazy" />
              </div>
              <div className="hub-card__name">{item.name}</div>
              <div className="note">{link ? `章节：${link.chapter}` : "章节：待确认"}</div>
              <div className="note">数据：{link?.data_name || "未匹配"}</div>
              <div className="note">脚本：{link?.script_name || "未匹配"}</div>
            </button>
          );
        })}
      </div>
      {selected ? (
        <div className="hub-preview" role="dialog" aria-label={`图件预览 ${selected.name}`}>
          <div className="hub-preview__head">
            <strong>{selected.name}</strong>
            <button type="button" className="btn btn--sm" onClick={() => setSelected(null)}>
              关闭
            </button>
          </div>
          <img className="hub-preview__img" src={hubExtraApi.imageUrl(selected.id)} alt={selected.name} />
          <div className="mono note">{selected.rel_path}</div>
          {linkByFigure.get(selected.id) ? (
            <div className="note">
              数据：{linkByFigure.get(selected.id)?.data_name || "未匹配"} · 脚本：{linkByFigure.get(selected.id)?.script_name || "未匹配"} · 稿件：
              {linkByFigure.get(selected.id)?.manuscript_name || "未匹配"} · 章节：{linkByFigure.get(selected.id)?.chapter}
            </div>
          ) : (
            <div className="note">未匹配到数据/脚本/稿件（可在问题清单里核对孤儿图件）。</div>
          )}
          <button type="button" className="btn btn--sm btn--primary" onClick={() => { onOpenFile(selected.id); setSelected(null); }}>
            查看来龙去脉
          </button>
        </div>
      ) : null}
    </div>
  );
}

export function TableBrowser({ onOpenFile }: { onOpenFile: (id: number) => void }) {
  const [fileId, setFileId] = useState<number | null>(null);
  const [column, setColumn] = useState("");
  const [q, setQ] = useState("");
  const tables = useQuery({
    queryKey: ["hub", "tables"],
    queryFn: () => hubApi.files({ category: "表", limit: 100 }),
  });
  const items = tables.data?.items ?? [];
  const activeId = fileId ?? items[0]?.id ?? null;
  const preview = useQuery({
    queryKey: ["hub", "table", activeId, column, q],
    queryFn: () => hubExtraApi.table(activeId as number, column, q),
    enabled: activeId !== null,
  });
  if (tables.isLoading) return <Loading rows={4} />;
  if (tables.isError) return <ErrorBox error={tables.error} />;
  if (items.length === 0) return <p className="note">台账里还没有分类为「表」的表格文件。</p>;
  return (
    <div className="hub-tablebrowser">
      <div className="hub-pane__bar">
        <label className="note" htmlFor="hub-table-select">
          表格
        </label>
        <select
          id="hub-table-select"
          className="hub-select"
          value={activeId ?? ""}
          onChange={(event) => { setFileId(Number(event.target.value)); setColumn(""); setQ(""); }}
        >
          {items.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}（{item.task_no || item.category}）
            </option>
          ))}
        </select>
        <button type="button" className="btn btn--sm btn--ghost" onClick={() => activeId && onOpenFile(activeId)}>
          看台账位置
        </button>
      </div>
      {preview.isLoading ? <Loading rows={3} /> : null}
      {preview.isError ? <ErrorBox error={preview.error} /> : null}
      {preview.data ? (
        <>
          <div className="hub-pane__bar hub-pane__bar--wrap">
            <label className="note" htmlFor="hub-table-col">
              检索列
            </label>
            <select id="hub-table-col" className="hub-select" value={column} onChange={(event) => setColumn(event.target.value)}>
              <option value="">全部列</option>
              {preview.data.columns.map((col) => (
                <option key={col} value={col}>
                  {col}
                </option>
              ))}
            </select>
            <input
              className="hub__input"
              aria-label="表格检索关键词"
              placeholder="输入关键词过滤行"
              value={q}
              onChange={(event) => setQ(event.target.value)}
            />
            <a className="btn btn--sm" href={hubExtraApi.tableExportUrl(preview.data.file.id, column, q)} download>
              导出 CSV（过滤后最多 5000 行）
            </a>
          </div>
          <div className="mono note">
            {preview.data.file.rel_path} · 共 {preview.data.full_rows} 行{preview.data.truncated ? "（仅读取前 5000 行）" : ""} · 命中 {preview.data.matched_rows} 行 · 显示前 {preview.data.shown_rows} 行
          </div>
          <div className="hub-table-wrap" tabIndex={0}>
            <table className="table hub-table">
              <thead>
                <tr>
                  {preview.data.columns.map((col) => (
                    <th key={col}>{col}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.data.rows.map((row, index) => (
                  <tr key={index}>
                    {row.map((cell, cellIndex) => (
                      <td key={cellIndex} className="mono">
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="hub-stats-details">
            <summary>列统计（{preview.data.column_stats.length} 列）</summary>
            <div className="hub-table-wrap" tabIndex={0}>
              <table className="table hub-table">
                <thead>
                  <tr>
                    <th>列</th>
                    <th>非空</th>
                    <th>唯一值</th>
                    <th>最小</th>
                    <th>最大</th>
                    <th>均值</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.data.column_stats.map((stat) => (
                    <tr key={stat.name}>
                      <td>{stat.name}</td>
                      <td className="mono">{stat.non_null}</td>
                      <td className="mono">{stat.unique}</td>
                      <td className="mono">{stat.min ?? "—"}</td>
                      <td className="mono">{stat.max ?? "—"}</td>
                      <td className="mono">{stat.mean ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      ) : null}
    </div>
  );
}

export function HubSearch({ onOpenFile }: { onOpenFile: (id: number) => void }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const result = useQuery({
    queryKey: ["hub", "search", query],
    queryFn: () => hubExtraApi.search(query),
    enabled: query.length > 0,
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setQuery(input.trim());
  };
  return (
    <div className="hub-searchpanel">
      <form className="hub-pane__bar" onSubmit={submit}>
        <input
          className="hub__input"
          aria-label="全局搜索"
          placeholder="文件名＋全文＋语义三合一搜索"
          value={input}
          onChange={(event) => setInput(event.target.value)}
        />
        <button className="btn btn--sm btn--primary" type="submit" disabled={!input.trim()}>
          三合一搜索
        </button>
      </form>
      {result.isLoading ? <Loading rows={3} /> : null}
      {result.isError ? <ErrorBox error={result.error} /> : null}
      {result.data ? (
        <>
          <h3 className="hub-subtitle">文件名命中（{result.data.files.length}）</h3>
          {result.data.files.length === 0 ? <p className="note">无</p> : null}
          {result.data.files.map((item) => (
            <button key={`f-${item.id}`} type="button" className="hub-searchrow" onClick={() => onOpenFile(item.id)}>
              <span className="hub-tag">{item.category}</span> {item.name}
              <span className="mono note"> {item.rel_path}</span>
            </button>
          ))}
          <h3 className="hub-subtitle">全文命中（{result.data.fulltext.length}）</h3>
          {result.data.fulltext.length === 0 ? <p className="note">无（先在知识库导入台账文本资料）</p> : null}
          {result.data.fulltext.map((hit) => (
            <div key={`t-${hit.entry_id}`} className="hub-searchrow">
              <strong>{hit.title}</strong> <span className="mono note">{hit.source_path} · {hit.location}</span>
              <div className="note">{hit.snippet}</div>
            </div>
          ))}
          <h3 className="hub-subtitle">语义命中（本地哈希向量基线 · {result.data.semantic.length}）</h3>
          {result.data.semantic.length === 0 ? <p className="note">无</p> : null}
          {result.data.semantic.map((hit) => (
            <div key={`s-${hit.entry_id}`} className="hub-searchrow">
              <strong>{hit.title}</strong> <span className="hub-tag">得分 {hit.score}</span> <span className="mono note">{hit.source_path} · {hit.location}</span>
              <div className="note">{hit.snippet}</div>
            </div>
          ))}
        </>
      ) : (
        <p className="note">本地三合一检索：文件名来自台账元数据；全文与语义来自本机知识库（未联网）。</p>
      )}
    </div>
  );
}

export function AnalyzeBox({ file }: { file: HubFile }) {
  const [modality, setModality] = useState("bulk_rnaseq");
  const [groupColumn, setGroupColumn] = useState("");
  const [useGate, setUseGate] = useState(false);
  const run = useMutation({
    mutationFn: () => hubExtraApi.analyze(file.id, { modality, group_column: groupColumn.trim(), use_gate: useGate }),
  });
  if (!DATA_CATS.includes(file.category)) return null;
  return (
    <div className="hub-analyze">
      <h3 className="hub-subtitle">往下做：分析这个</h3>
      <div className="hub-pane__bar hub-pane__bar--wrap">
        <label className="note" htmlFor="hub-analyze-modality">
          模态
        </label>
        <select id="hub-analyze-modality" className="hub-select" value={modality} onChange={(event) => setModality(event.target.value)}>
          <option value="bulk_rnaseq">bulk RNA-seq</option>
          <option value="microbiome_16s">16S 扩增子</option>
          <option value="metabolomics">靶向代谢组</option>
          <option value="scrna">单细胞 RNA-seq</option>
          <option value="spatial">空间转录组</option>
        </select>
        <input
          className="hub__input hub__input--sm"
          aria-label="分组列"
          placeholder="分组列（可选）"
          value={groupColumn}
          onChange={(event) => setGroupColumn(event.target.value)}
        />
        <label className="note hub-check">
          <input type="checkbox" checked={useGate} onChange={(event) => setUseGate(event.target.checked)} /> 先跑数据门禁
        </label>
        <button type="button" className="btn btn--sm btn--primary" disabled={run.isPending} onClick={() => run.mutate()}>
          {run.isPending ? "调用 OmicsFlow…" : "分析这个"}
        </button>
      </div>
      {run.isError ? <p className="hub__error" role="alert">分析失败：{run.error instanceof Error ? run.error.message : String(run.error)}</p> : null}
      {run.data ? (
        <div className="note">
          已登记运行 #{run.data.run_id}（{run.data.package.delivery_version || "版本未标注"}，图件 {run.data.package.figure_count ?? 0} 个；
          输入哈希 <span className="mono">{run.data.input_sha256.slice(0, 12)}…</span>）。{" "}
          <a href={`#/analysis`}>到分析页查看</a> · 结果已写入本机台账血缘。
        </div>
      ) : null}
    </div>
  );
}
