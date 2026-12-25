/** 研究数据台账：只读扫描目录 → 文件树 + 问题清单 + 对照表 + 来龙去脉 + 找最新版。 */

import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  hubApi,
  hubExtraApi,
  type HubChainItem,
  type HubFile,
  type HubFinding,
  type HubLatest,
  type HubLink,
} from "../api/hub";
import { ErrorBox, Loading } from "../components/Bits";
import { AnalyzeBox, FigureGallery, HubSearch, RawDataView, TableBrowser } from "./hub/HubExtra";

const KIND_LABEL: Record<string, string> = {
  duplicate: "重复文件",
  orphan_file: "孤儿文件",
  stale_figure: "可能过期的图",
  stale_numbers: "论文数字可能过期",
  version_conflict: "稿件版本冲突",
};
const CHAPTERS = ["待确认", "结果", "方法", "讨论", "补充材料"];
type HubTab = "files" | "issues" | "links" | "raw" | "gallery" | "tables" | "search";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function formatDate(epoch?: number | null): string {
  if (!epoch) return "—";
  const d = new Date(epoch * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatDay(epoch?: number | null): string {
  return formatDate(epoch).slice(0, 10);
}

export default function ResearchHub() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [category, setCategory] = useState("");
  const [dir, setDir] = useState("");
  const [filesQ, setFilesQ] = useState("");
  const [tab, setTab] = useState<HubTab>("files");
  const [activeKind, setActiveKind] = useState("");
  const [linkStatus, setLinkStatus] = useState("");
  const [latestQ, setLatestQ] = useState("");
  const [latest, setLatest] = useState<HubLatest | null>(null);
  const [latestBusy, setLatestBusy] = useState(false);
  const [latestError, setLatestError] = useState<string | null>(null);
  const [chapterDraft, setChapterDraft] = useState<Record<number, string>>({});
  const [scanError, setScanError] = useState<string | null>(null);

  const overview = useQuery({ queryKey: ["hub", "overview"], queryFn: hubApi.overview });
  const scan = overview.data?.scan ?? null;
  const tree = useQuery({ queryKey: ["hub", "tree"], queryFn: hubApi.tree, enabled: Boolean(scan) });
  const files = useQuery({
    queryKey: ["hub", "files", category, dir, filesQ],
    queryFn: () => hubApi.files({ category, dir, q: filesQ, limit: 150 }),
    enabled: Boolean(scan),
  });
  const findings = useQuery({
    queryKey: ["hub", "findings", activeKind],
    queryFn: () => hubApi.findings(activeKind, 100),
    enabled: Boolean(scan) && tab === "issues",
  });
  const links = useQuery({
    queryKey: ["hub", "links", linkStatus],
    queryFn: () => hubApi.links(linkStatus, 120),
    enabled: Boolean(scan),
  });
  const prov = useQuery({
    queryKey: ["hub", "prov", selectedId],
    queryFn: () => hubExtraApi.provenance(selectedId as number),
    enabled: selectedId !== null,
  });

  useEffect(() => {
    if (selectedId === null && links.data && links.data.items.length > 0) {
      setSelectedId(links.data.items[0].figure_file_id);
    }
  }, [links.data, selectedId]);

  const scanMutation = useMutation({
    mutationFn: () => hubApi.scan(),
    onMutate: () => setScanError(null),
    onError: (err) => setScanError(err instanceof Error ? err.message : String(err)),
    onSuccess: () => {
      setSelectedId(null);
      setLatest(null);
      void queryClient.invalidateQueries({ queryKey: ["hub"] });
    },
  });
  const verifyMutation = useMutation({
    mutationFn: ({ id, verified }: { id: number; verified: boolean }) =>
      hubApi.verifyFinding(id, verified),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["hub", "findings"] });
      void queryClient.invalidateQueries({ queryKey: ["hub", "overview"] });
    },
  });
  const confirmMutation = useMutation({
    mutationFn: ({ id, chapter }: { id: number; chapter: string }) => hubApi.confirmLink(id, chapter),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["hub", "links"] });
      void queryClient.invalidateQueries({ queryKey: ["hub", "prov"] });
      void queryClient.invalidateQueries({ queryKey: ["hub", "overview"] });
    },
  });

  const submitLatest = async (event: FormEvent) => {
    event.preventDefault();
    const query = latestQ.trim();
    if (!query) return;
    setLatestBusy(true);
    setLatestError(null);
    try {
      setLatest(await hubApi.latest(query));
    } catch (err) {
      setLatestError(err instanceof Error ? err.message : String(err));
    } finally {
      setLatestBusy(false);
    }
  };

  const openFile = (id: number) => {
    setSelectedId(id);
  };

  const renderChainButton = (item: HubChainItem | HubFile, role?: string) => (
    <button
      key={`${role || ""}-${item.id}`}
      type="button"
      className={`hub-chain__item${selectedId === item.id ? " is-current" : ""}`}
      onClick={() => openFile(item.id)}
    >
      <span className="hub-chain__role mono">{role || ("role" in item ? item.role : item.category)}</span>
      <span className="hub-chain__name">{item.name}</span>
      <span className="hub-chain__path mono">{"rel_path" in item ? item.rel_path : ""}</span>
    </button>
  );

  if (overview.isLoading) return <Loading rows={5} />;
  if (overview.isError) {
    return <ErrorBox error={overview.error} />;
  }

  const data = overview.data;
  const counts = data?.findings_counts ?? {};
  const latestFile = latest?.latest ?? null;

  return (
    <div className="hub">
      <div className="hub__head">
        <div>
          <div className="hub__eyebrow mono">RESEARCH LEDGER · 只读台账</div>
          <h1 className="hub__title">研究数据台账</h1>
          <p className="hub__sub">
            只读扫描本机研究目录，不改动、不复制原文件。文件、图件、数据与稿件版本按任务号与文件名建立联系；
            问题清单供你逐条核对，系统不替你判定「属实」。
          </p>
        </div>
        <div className="hub__scan">
          <div className="mono hub__root" title={scan?.root_path || data?.default_root || ""}>
            {scan?.root_path || data?.default_root || "—"}
          </div>
          <div className="hub__scan-meta">
            {scan ? (
              <>
                上次扫描 {scan.finished_at.replace("T", " ").slice(0, 16)} · {scan.files_total.toLocaleString()} 个文件 ·{" "}
                {formatBytes(scan.total_bytes)} · {scan.duration_ms} ms · 哈希上限 {formatBytes(scan.hash_limit_bytes)}
                （超大跳过 {scan.skipped_large}）
              </>
            ) : (
              "尚未扫描"
            )}
          </div>
          <div className="hub__scan-actions">
            <button
              className="btn btn--primary btn--sm"
              type="button"
              data-testid="hub-scan"
              disabled={scanMutation.isPending}
              onClick={() => scanMutation.mutate()}
            >
              {scanMutation.isPending ? "正在只读扫描…" : scan ? "重新扫描" : "开始只读扫描"}
            </button>
            {scanMutation.isPending ? <span className="note">大目录可能需要十几秒，原文件不会被修改</span> : null}
          </div>
          {scanError ? (
            <p className="hub__error" role="alert">
              扫描失败：{scanError}
            </p>
          ) : null}
        </div>
      </div>

      <form className="hub__latest" onSubmit={submitLatest}>
        <label className="hub__latest-label" htmlFor="hub-latest-q">
          找最新版
        </label>
        <input
          id="hub-latest-q"
          className="hub__input"
          type="text"
          value={latestQ}
          onChange={(event) => setLatestQ(event.target.value)}
          placeholder="输入文件名 / 任务号 / 日期，例如 N-12 或 行为学 或 20260110"
        />
        <button className="btn btn--sm" type="submit" disabled={latestBusy || !latestQ.trim()}>
          {latestBusy ? "查找中…" : "查最新"}
        </button>
        {latestError ? (
          <span className="hub__error" role="alert">
            {latestError}
          </span>
        ) : null}
        {latest ? (
          <div className="hub__latest-result" data-testid="hub-latest-result">
            {latestFile ? (
              <>
                <span className="hub-tag hub-tag--ok">最新版</span>
                <strong>{latestFile.name}</strong>
                <span className="mono note">
                  {latestFile.file_date || formatDay(latestFile.mtime)} · {latestFile.rel_path}
                </span>
                {latest.ancestors.length > 0 ? (
                  <span className="note">历史版本 {latest.ancestors.length} 个：{latest.ancestors.slice(0, 3).map((item) => item.name).join("、")}{latest.ancestors.length > 3 ? " 等" : ""}</span>
                ) : (
                  <span className="note">未发现更早版本</span>
                )}
                <button className="btn btn--sm btn--ghost" type="button" onClick={() => openFile(latestFile.id)}>
                  看它的来龙去脉
                </button>
              </>
            ) : (
              <span className="note">没有匹配「{latest.query}」的文件</span>
            )}
          </div>
        ) : null}
      </form>

      {!scan ? (
        <div className="hub__empty">
          <div className="hub__empty-title">台账还没有扫描记录</div>
          <p className="note">点「开始只读扫描」扫描默认目录（{data?.default_root}）。只记录路径、大小、时间与哈希，不会移动或改写任何文件。</p>
        </div>
      ) : (
        <>
          <div className="hub__stats">
            {[
              ["文件", scan.files_total.toLocaleString()],
              ["已哈希", scan.hashed.toLocaleString()],
              ["超大跳过哈希", scan.skipped_large.toLocaleString()],
              ["重复文件", (counts.duplicate ?? 0).toLocaleString()],
              ["可能过期图件", (counts.stale_figure ?? 0).toLocaleString()],
              ["论文数字可能过期", (counts.stale_numbers ?? 0).toLocaleString()],
              ["孤儿文件", (counts.orphan_file ?? 0).toLocaleString()],
              ["稿件版本冲突", (counts.version_conflict ?? 0).toLocaleString()],
              ["对照已确认", `${data?.links.confirmed ?? 0}/${data?.links.total ?? 0}`],
            ].map(([label, value]) => (
              <button
                key={label}
                type="button"
                className="hub-stat"
                onClick={() => {
                  if (label === "重复文件") { setTab("issues"); setActiveKind("duplicate"); }
                  else if (label === "可能过期图件") { setTab("issues"); setActiveKind("stale_figure"); }
                  else if (label === "论文数字可能过期") { setTab("issues"); setActiveKind("stale_numbers"); }
                  else if (label === "孤儿文件") { setTab("issues"); setActiveKind("orphan_file"); }
                  else if (label === "稿件版本冲突") { setTab("issues"); setActiveKind("version_conflict"); }
                  else if (label === "对照已确认") { setTab("links"); }
                  else { setTab("files"); }
                }}
              >
                <span className="hub-stat__label">{label}</span>
                <span className="hub-stat__value mono">{value}</span>
              </button>
            ))}
          </div>

          <div className="hub__grid">
            <aside className="hub__tree" aria-label="文件树">
              <div className="hub__pane-head">
                <h2>文件树</h2>
                <button className="btn btn--sm btn--ghost" type="button" onClick={() => { setCategory(""); setDir(""); setTab("files"); }}>
                  全部
                </button>
              </div>
              <div className="hub__tree-list">
                {(tree.data?.categories ?? []).map((cat) => (
                  <div key={cat.category} className="hub-tree__cat">
                    <button
                      type="button"
                      className={`hub-tree__cat-btn${category === cat.category && !dir ? " is-active" : ""}`}
                      onClick={() => { setCategory(cat.category); setDir(""); setTab("files"); }}
                    >
                      <span>{cat.category}</span>
                      <span className="mono note">{cat.count.toLocaleString()}</span>
                    </button>
                    {category === cat.category ? (
                      <div className="hub-tree__dirs">
                        {cat.dirs.slice(0, 40).map((item) => (
                          <button
                            key={`${cat.category}-${item.parent_dir}`}
                            type="button"
                            className={`hub-tree__dir${dir === item.parent_dir ? " is-active" : ""}`}
                            title={item.parent_dir || "（根目录）"}
                            onClick={() => { setDir(item.parent_dir); setTab("files"); }}
                          >
                            <span className="hub-tree__dir-name">{item.parent_dir || "（根目录）"}</span>
                            <span className="mono note">{item.count}</span>
                          </button>
                        ))}
                        {cat.dirs_total > 40 ? <span className="note">仅列前 40 个目录（共 {cat.dirs_total} 个）</span> : null}
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            </aside>

            <section className="hub__main">
              <div className="hub__tabs" role="tablist" aria-label="台账视图">
                {([
                  ["files", "文件"],
                  ["issues", `问题清单 ${(Object.values(counts).reduce((a, b) => a + b, 0)).toLocaleString()}`],
                  ["links", `图-数据-章节对照 ${data?.links.total ?? 0}`],
                  ["raw", "原始数据"],
                  ["gallery", "图库"],
                  ["tables", "表格"],
                  ["search", "全局搜索"],
                ] as const).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={tab === key}
                    className={`hub-tab${tab === key ? " is-active" : ""}`}
                    onClick={() => setTab(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {tab === "files" ? (
                <div className="hub-pane">
                  <div className="hub-pane__bar">
                    <input
                      className="hub__input"
                      type="search"
                      aria-label="筛选文件"
                      placeholder="按文件名 / 路径 / 任务号筛选"
                      value={filesQ}
                      onChange={(event) => setFilesQ(event.target.value)}
                    />
                    <span className="note">
                      {category || "全部类别"}{dir ? ` · ${dir}` : ""} · 共 {(files.data?.total ?? 0).toLocaleString()} 个
                    </span>
                  </div>
                  {files.isLoading ? <Loading rows={4} /> : null}
                  {files.data && files.data.items.length === 0 ? <p className="note">当前筛选没有文件。</p> : null}
                  <div className="hub-table-wrap" tabIndex={0}>
                    <table className="table hub-table">
                      <thead>
                        <tr>
                          <th>文件</th>
                          <th>类别</th>
                          <th>任务</th>
                          <th>日期</th>
                          <th>大小</th>
                          <th>哈希</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(files.data?.items ?? []).map((item) => (
                          <tr
                            key={item.id}
                            className={selectedId === item.id ? "is-selected" : ""}
                            data-testid={`hub-file-row-${item.id}`}
                          >
                            <td>
                              <button type="button" className="hub-file-btn" onClick={() => openFile(item.id)}>
                                {item.name}
                              </button>
                              <div className="mono note hub-file-path">{item.parent_dir || "（根目录）"}</div>
                            </td>
                            <td>{item.category}</td>
                            <td className="mono">{item.task_no || "—"}</td>
                            <td className="mono">{item.file_date || formatDay(item.mtime)}</td>
                            <td className="mono">{formatBytes(item.size_bytes)}</td>
                            <td className="mono">{item.hash_status === "skipped_large" ? "超大跳过" : item.sha256 ? item.sha256.slice(0, 10) : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}

              {tab === "issues" ? (
                <div className="hub-pane">
                  <div className="hub-pane__bar hub-pane__bar--wrap">
                    <button
                      type="button"
                      className={`hub-chip${activeKind === "" ? " is-active" : ""}`}
                      onClick={() => setActiveKind("")}
                    >
                      全部
                    </button>
                    {Object.entries(KIND_LABEL).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        className={`hub-chip${activeKind === key ? " is-active" : ""}`}
                        onClick={() => setActiveKind(key)}
                      >
                        {label} {(counts[key] ?? 0).toLocaleString()}
                      </button>
                    ))}
                  </div>
                  <p className="note">清单按严重度排序，最多显示 100 条；请逐条核对，点「核对属实」只记录你的确认，不代表系统判定。</p>
                  {findings.isLoading ? <Loading rows={4} /> : null}
                  <div className="hub-findings">
                    {(findings.data?.items ?? []).map((item: HubFinding) => (
                      <div key={item.id} className={`hub-finding hub-finding--${item.severity}`}>
                        <div className="hub-finding__head">
                          <span className="hub-tag">{KIND_LABEL[item.kind] || item.kind}</span>
                          <strong>{item.title}</strong>
                          {item.task_no ? <span className="mono note">{item.task_no}</span> : null}
                          <button
                            type="button"
                            className={`btn btn--sm${item.verified ? " btn--primary" : " btn--ghost"}`}
                            onClick={() => verifyMutation.mutate({ id: item.id, verified: !item.verified })}
                          >
                            {item.verified ? "已核对属实" : "核对属实"}
                          </button>
                        </div>
                        <div className="hub-finding__detail note">{item.detail}</div>
                      </div>
                    ))}
                    {findings.data && findings.data.items.length === 0 ? <p className="note">该类没有问题。</p> : null}
                  </div>
                </div>
              ) : null}

              {tab === "links" ? (
                <div className="hub-pane">
                  <div className="hub-pane__bar hub-pane__bar--wrap">
                    {[
                      ["", "全部"],
                      ["pending", "待确认"],
                      ["auto", "自动匹配"],
                      ["confirmed", "已确认"],
                    ].map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        className={`hub-chip${linkStatus === key ? " is-active" : ""}`}
                        onClick={() => setLinkStatus(key)}
                      >
                        {label}
                      </button>
                    ))}
                    <span className="note">自动 {data?.links.auto ?? 0} · 待确认 {data?.links.pending ?? 0} · 已确认 {data?.links.confirmed ?? 0}</span>
                  </div>
                  {links.isLoading ? <Loading rows={4} /> : null}
                  <div className="hub-table-wrap" tabIndex={0}>
                    <table className="table hub-table hub-table--links">
                      <thead>
                        <tr>
                          <th>图件</th>
                          <th>数据</th>
                          <th>脚本</th>
                          <th>稿件版本</th>
                          <th>章节</th>
                          <th>状态</th>
                          <th>确认</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(links.data?.items ?? []).map((item: HubLink) => {
                          const draft = chapterDraft[item.id] ?? item.chapter;
                          return (
                            <tr key={item.id}>
                              <td>
                                <button type="button" className="hub-file-btn" onClick={() => openFile(item.figure_file_id)}>
                                  {item.figure_name}
                                </button>
                              </td>
                              <td className="mono note">{item.data_name || "—"}</td>
                              <td className="mono note">{item.script_name || "—"}</td>
                              <td className="mono note">{item.manuscript_name || "—"}</td>
                              <td>
                                <select
                                  className="hub-select"
                                  aria-label={`章节 ${item.figure_name}`}
                                  value={draft}
                                  onChange={(event) => setChapterDraft((prev) => ({ ...prev, [item.id]: event.target.value }))}
                                >
                                  {CHAPTERS.map((chapter) => (
                                    <option key={chapter} value={chapter}>
                                      {chapter}
                                    </option>
                                  ))}
                                </select>
                              </td>
                              <td>{item.status === "confirmed" ? "已确认" : item.status === "auto" ? "自动匹配" : "待确认"}</td>
                              <td>
                                <button
                                  type="button"
                                  className="btn btn--sm btn--ghost"
                                  disabled={confirmMutation.isPending}
                                  onClick={() => confirmMutation.mutate({ id: item.id, chapter: draft })}
                                >
                                  确认
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}
              {tab === "raw" ? (
                <div className="hub-pane">
                  <RawDataView onOpenFile={openFile} />
                </div>
              ) : null}

              {tab === "gallery" ? (
                <div className="hub-pane">
                  <FigureGallery onOpenFile={openFile} />
                </div>
              ) : null}

              {tab === "tables" ? (
                <div className="hub-pane">
                  <TableBrowser onOpenFile={openFile} />
                </div>
              ) : null}

              {tab === "search" ? (
                <div className="hub-pane">
                  <HubSearch onOpenFile={openFile} />
                </div>
              ) : null}

            </section>

            <aside className="hub__prov" aria-label="文件来龙去脉">
              <div className="hub__pane-head">
                <h2>来龙去脉</h2>
              </div>
              {selectedId === null ? (
                <p className="note">点左侧文件列表中的任意文件，查看它从数据 → 脚本 → 图件 → 稿件章节的链路。</p>
              ) : prov.isLoading ? (
                <Loading rows={4} />
              ) : prov.isError ? (
                <ErrorBox error={prov.error} />
              ) : prov.data ? (
                <div className="hub-prov">
                  <div className="hub-prov__head">
                    <strong>{prov.data.file.name}</strong>
                    <div className="mono note">{prov.data.file.rel_path}</div>
                    <div className="hub-prov__meta">
                      <span className="hub-tag">{prov.data.file.category}</span>
                      {prov.data.file.task_no ? <span className="hub-tag">{prov.data.file.task_no}</span> : null}
                      <span className="mono note">
                        {prov.data.file.file_date || formatDay(prov.data.file.mtime)} · {formatBytes(prov.data.file.size_bytes)}
                      </span>
                      <span className="mono note">
                        {prov.data.file.hash_status === "skipped_large"
                          ? "超大文件：跳过哈希"
                          : prov.data.file.sha256
                            ? `sha256 ${prov.data.file.sha256.slice(0, 16)}…`
                            : "未哈希"}
                      </span>
                    </div>
                  </div>
                  <h3 className="hub-subtitle">链路（点节点可跳转）</h3>
                  <div className="hub-chain" data-testid="hub-chain">
                    {[...(prov.data.chain ?? [])].reverse().map((item) => renderChainButton(item, item.role))}
                  </div>
                  {prov.data.links.length > 0 ? (
                    <>
                      <h3 className="hub-subtitle">图-数据-章节对照</h3>
                      {prov.data.links.map((link) => (
                        <div key={link.id} className="hub-linkrow">
                          <div>
                            <span className="hub-tag">{link.chapter}</span>{" "}
                            <span className="note">
                              {link.status === "confirmed" ? "已确认" : link.status === "auto" ? "自动匹配" : "待确认"} · 置信度{" "}
                              {Math.round(link.confidence * 100)}% · {link.note}
                            </span>
                          </div>
                          <button
                            type="button"
                            className="btn btn--sm btn--ghost"
                            disabled={confirmMutation.isPending}
                            onClick={() => confirmMutation.mutate({ id: link.id, chapter: link.chapter })}
                          >
                            确认此章节
                          </button>
                        </div>
                      ))}
                    </>
                  ) : null}
                  {prov.data.siblings.length > 0 ? (
                    <>
                      <h3 className="hub-subtitle">同任务文件</h3>
                      <div className="hub-siblings">
                        {prov.data.siblings.slice(0, 8).map((item) => (
                          <button key={item.id} type="button" className="hub-sibling" onClick={() => openFile(item.id)}>
                            <span className="mono note">{item.category}</span> {item.name}
                          </button>
                        ))}
                      </div>
                    </>
                  ) : null}
                  {prov.data.runs && prov.data.runs.length > 0 ? (
                    <>
                      <h3 className="hub-subtitle">分析运行</h3>
                      {prov.data.runs.map((item) => (
                        <div key={item.run_id} className="note">
                          #{item.run_id} {item.recipe_name} · {item.status}{" "}
                          <a href="#/analysis">在分析页查看</a>
                        </div>
                      ))}
                    </>
                  ) : null}
                  {prov.data.knowledge && prov.data.knowledge.length > 0 ? (
                    <>
                      <h3 className="hub-subtitle">相关知识库条目</h3>
                      {prov.data.knowledge.map((item) => (
                        <div key={item.id} className="note">
                          {item.title} <span className="mono">{item.source_path}</span>{" "}
                          <a href="#/knowledge">知识库</a>
                        </div>
                      ))}
                    </>
                  ) : null}
                  <AnalyzeBox file={prov.data.file} />
                  <h3 className="hub-subtitle">时间线</h3>
                  <ol className="hub-timeline">
                    {[...(prov.data.chain ?? [])]
                      .sort((a, b) => (a.mtime || 0) - (b.mtime || 0))
                      .map((item) => (
                        <li key={`tl-${item.id}`}>
                          <span className="mono note">{formatDate(item.mtime)}</span>{" "}
                          <span className="note">{item.role || item.category}</span> {item.name}
                        </li>
                      ))}
                  </ol>
                </div>
              ) : null}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
