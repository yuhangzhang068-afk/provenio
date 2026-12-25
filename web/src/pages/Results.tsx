/** 结果与报告：结果集对比、中文报告与方法段、老师站点、复现包与批注导回（PW-W4）。 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { api } from "../api/client";
import type { ReportOut } from "../api/client";
import { Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { FileDrop } from "../components/Controls";
import { ConsistencyBadge } from "../components/Consistency";
import { RunCheckBadge } from "../components/RunCheckBadge";
import { navigate, useHashQuery } from "../router";

const SHARE_OPTIONS: { key: string; label: string; hint: string }[] = [
  { key: "metrics", label: "指标摘要", hint: "每次运行的关键数字（分组数、显著项等）" },
  { key: "tables", label: "结果表", hint: "各结果表前 20 行预览" },
  { key: "methods", label: "方法学段落", hint: "自动生成的中文方法描述" },
  { key: "figures", label: "图件", hint: "运行产出的图（SVG）" },
  { key: "data", label: "原始数据表", hint: "把本次分析的输入表副本放进站点 data/ 目录" },
];

function fmt(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.map((v) => String(v)).join("、");
  if (typeof value === "number" && !Number.isInteger(value)) return String(Number(value.toPrecision(4)));
  return String(value);
}

export default function ResultsPage() {
  const queryClient = useQueryClient();
  const urlParams = useHashQuery();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [title, setTitle] = useState("");
  const [share, setShare] = useState<Record<string, boolean>>({
    metrics: true,
    tables: true,
    methods: true,
    figures: true,
    data: false,
  });
  const [activeId, setActiveId] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [paste, setPaste] = useState("");
  const [annotFile, setAnnotFile] = useState<File | null>(null);
  const [siteInfo, setSiteInfo] = useState<Record<number, string>>({});

  const runsQuery = useQuery({
    queryKey: ["runs", "all-for-report"],
    queryFn: () => api.runs(null, 80),
  });
  const reportsQuery = useQuery({ queryKey: ["reports"], queryFn: () => api.reports(50) });
  const selectedIds = useMemo(
    () => Array.from(selected).sort((a, b) => a - b),
    [selected],
  );
  const compareQuery = useQuery({
    queryKey: ["compare-runs", selectedIds.join(",")],
    queryFn: () => api.compareRuns(selectedIds),
    enabled: selectedIds.length > 0,
    retry: false,
  });
  const annotationsQuery = useQuery({
    queryKey: ["report-annotations", activeId],
    queryFn: () => api.reportAnnotations(activeId as number),
    enabled: activeId !== null,
  });

  useEffect(() => {
    const qReport = Number(urlParams.get("report"));
    if (qReport && !activeId) setActiveId(qReport);
    const qRuns = urlParams.get("runs");
    if (qRuns) {
      const ids = qRuns
        .split(",")
        .map((item) => Number(item.trim()))
        .filter((n) => Number.isFinite(n) && n > 0);
      if (ids.length) setSelected(new Set(ids));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (activeId === null && reportsQuery.data?.items.length) {
      setActiveId(reportsQuery.data.items[0].id);
    }
  }, [reportsQuery.data, activeId]);

  const createMutation = useMutation({
    mutationFn: () =>
      api.createReport({ title: title.trim(), run_ids: selectedIds, share }),
    onSuccess: (report) => {
      queryClient.invalidateQueries({ queryKey: ["reports"] });
      queryClient.invalidateQueries({ queryKey: ["consistency-status"] });
      setActiveId(report.id);
      setNotice(`已生成报告 #${report.id}：${report.title}`);
      setTitle("");
    },
  });

  const siteMutation = useMutation({
    mutationFn: (id: number) => api.exportSite(id),
    onSuccess: (info) => {
      setSiteInfo((prev) => ({ ...prev, [info.report_id]: info.dir }));
      setNotice(
        `站点已生成：${info.files.length + 1} 个文件。整个文件夹可直接拷给老师，双击 index.html 打开。`,
      );
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.deleteReport(id),
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: ["reports"] });
      queryClient.invalidateQueries({ queryKey: ["consistency-status"] });
      if (activeId === id) setActiveId(null);
    },
  });

  const importMutation = useMutation({
    mutationFn: ({ id, content }: { id: number; content: string }) =>
      api.importAnnotations(id, { content }),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ["report-annotations", activeId] });
      setNotice(`已导入批注，共 ${data.count} 条`);
      setPaste("");
    },
  });

  const okRuns = (runsQuery.data?.items ?? []).filter((run) => run.status === "ok");
  const reports = reportsQuery.data?.items ?? [];
  const [exportNote, setExportNote] = useState<string | null>(null);
  const [manifest, setManifest] = useState<{ count: number; generated_at: string; items: Array<{ kind: string; name: string; sha256: string }> } | null>(null);
  const activeReport: ReportOut | undefined = reports.find((r) => r.id === activeId);
  const compare = compareQuery.data;

  const toggleRun = (id: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const importFromFile = (file: File) => {
    if (activeId === null) return;
    const reader = new FileReader();
    reader.onload = () => {
      importMutation.mutate({ id: activeId, content: String(reader.result ?? "") });
    };
    reader.readAsText(file);
  };

  if (runsQuery.isLoading || reportsQuery.isLoading) return <Loading rows={4} />;
  if (runsQuery.error) return <ErrorBox error={runsQuery.error} />;
  if (reportsQuery.error) return <ErrorBox error={reportsQuery.error} />;

  return (
    <>
      <Section
        title="结果与报告"
        hint="勾选若干次分析运行，生成中文报告与方法学段落；导出老师可直接打开的静态站点与可复核的复现包"
      >
        <div className="toolbar" style={{ gap: 8, marginBottom: 10 }}>
          <button
            type="button"
            className="btn btn--sm"
            data-testid="hash-manifest"
            onClick={() => {
              void api.hashManifest().then((m) => { setManifest(m); setExportNote(`哈希清单：${m.count} 条`); }).catch((e: Error) => setExportNote(e.message));
            }}
          >
            导出哈希清单
          </button>
          {manifest ? (
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => {
                const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = "provenio-hash-manifest.json";
                a.click();
                URL.revokeObjectURL(url);
              }}
            >
              下载 JSON
            </button>
          ) : null}
          {activeId !== null ? (
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              data-testid="report-pdf"
              onClick={() => {
                void api.reportPdf(activeId).then((r) => setExportNote(`PDF 已生成（${(r.size / 1024).toFixed(0)} KB），已在新标签打开`)).catch((e: Error) => setExportNote(e.message));
              }}
            >
              导出中文报告 PDF
            </button>
          ) : null}
          {exportNote ? <span className="note" data-testid="export-note">{exportNote}</span> : null}
        </div>
        {manifest ? (
          <div className="note mono" style={{ marginBottom: 10, maxHeight: 90, overflow: "auto" }}>
            {manifest.items.slice(0, 6).map((item) => `${item.kind} · ${item.name} · ${item.sha256.slice(0, 16)}…`).join(" ｜ ")}
          </div>
        ) : null}
        <div className="analysis-layout">
          <div className="panel">
            <div className="field__label">选择分析运行（可多选对比）</div>
            {okRuns.length === 0 ? (
              <Empty>还没有成功的分析运行。先到「分析」页跑一个模块。</Empty>
            ) : (
              <div className="dataset-list" style={{ marginTop: 8 }}>
                {okRuns.map((run) => (
                  <label
                    key={run.id}
                    className={`dataset-item ${selected.has(run.id) ? "is-active" : ""}`}
                    style={{ cursor: "pointer" }}
                  >
                    <input
                      type="checkbox"
                      checked={selected.has(run.id)}
                      onChange={() => toggleRun(run.id)}
                    />
                    <span className="dataset-item__name">
                      #{run.id} {run.recipe_name}
                    </span>
                    <span className="dataset-item__meta">
                      {run.dataset_name} · {String(run.created_at).replace("T", " ").slice(5, 16)}
                    </span>
                  </label>
                ))}
              </div>
            )}
            <div className="param-form">
              <label className="field">
                报告标题
                <input
                  type="text"
                  placeholder="例如：小鼠体重与炎症因子分析报告"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </label>
              <div>
                <div className="field__label">勾选要分享给老师的内容（未勾选的不进报告、站点与复现包）</div>
                {SHARE_OPTIONS.map((opt) => (
                  <label key={opt.key} className="field field--check" title={opt.hint}>
                    <input
                      type="checkbox"
                      checked={Boolean(share[opt.key])}
                      onChange={(e) => setShare((prev) => ({ ...prev, [opt.key]: e.target.checked }))}
                    />
                    <span>
                      {opt.label}
                      <span className="field__help"> · {opt.hint}</span>
                    </span>
                  </label>
                ))}
              </div>
              <button
                type="button"
                className="btn btn--primary"
                disabled={selectedIds.length === 0 || createMutation.isPending}
                onClick={() => createMutation.mutate()}
              >
                {createMutation.isPending ? "生成中…" : "生成报告"}
              </button>
              {createMutation.error ? <ErrorBox error={createMutation.error} /> : null}
            </div>
          </div>

          <div>
            {notice ? <div className="note">{notice}</div> : null}
            {selectedIds.length > 0 ? (
              <Section
                title="结果集对比"
                hint={
                  compare
                    ? compare.same_recipe
                      ? "同一模块：只列出有差异的参数，以及各次运行的指标与结果表形状"
                      : "不同模块：参数与指标仅并排对照，不做显著性比较"
                    : undefined
                }
              >
                {compareQuery.isLoading ? <Loading rows={2} /> : null}
                {compareQuery.error ? <ErrorBox error={compareQuery.error} /> : null}
                {compare ? (
                  <>
                    <div className="tiles">
                      {compare.items.map((item) => (
                        <div className="tile" key={item.id}>
                          <div className="tile__label">#{item.id} {item.recipe_name}</div>
                          <div className="tile__value">{fmt(item.duration_ms)} ms</div>
                          <div className="note">
                            {item.dataset_name} · {String(item.created_at).replace("T", " ").slice(0, 19)}
                          </div>
                        </div>
                      ))}
                    </div>
                    {compare.param_rows.length > 0 ? (
                      <div className="table-scroll">
                        <table className="table">
                          <thead>
                            <tr>
                              <th>参数</th>
                              {compare.items.map((item) => (
                                <th key={item.id}>#{item.id}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {compare.param_rows.map((row) => (
                              <tr key={row.key}>
                                <td>{row.key}</td>
                                {row.values.map((value, idx) => (
                                  <td key={idx}>{fmt(value)}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <div className="note">各次运行的参数完全一致。</div>
                    )}
                    <div className="table-scroll">
                      <table className="table">
                        <thead>
                          <tr>
                            <th>指标</th>
                            {compare.items.map((item) => (
                              <th key={item.id}>#{item.id}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {compare.metric_rows.map((row) => (
                            <tr key={row.label}>
                              <td>{row.label}</td>
                              {row.values.map((value, idx) => (
                                <td key={idx}>{fmt(value)}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {compare.table_rows.length > 0 ? (
                      <div className="table-scroll">
                        <table className="table">
                          <thead>
                            <tr>
                              <th>结果表（行×列）</th>
                              {compare.items.map((item) => (
                                <th key={item.id}>#{item.id}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {compare.table_rows.map((row) => (
                              <tr key={row.name}>
                                <td>{row.name}</td>
                                {row.shapes.map((shape, idx) => (
                                  <td key={idx}>{shape ?? "—"}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : null}
                    {compare.methods_differ ? (
                      <div className="note">方法学段落不同：通常是检验方法或校正方式不同，写报告前请确认选哪一次。</div>
                    ) : null}
                  </>
                ) : null}
              </Section>
            ) : null}

            {activeReport ? (
              <Section
                title={`报告预览 · ${activeReport.title}`}
                hint={
                  <>
                    <ConsistencyBadge kind="reports" id={activeReport.id} /> 报告 #{activeReport.id} · 运行{" "}
                    {activeReport.run_ids.map((id) => (
                      <span key={id} style={{ marginRight: 8 }}>
                        #{id} <RunCheckBadge runId={id} allowCheck />
                      </span>
                    ))}
                  </>
                }
              >
                <div className="toolbar" style={{ marginBottom: 10 }}>
                  <button
                    type="button"
                    className="btn btn--primary btn--sm"
                    disabled={siteMutation.isPending}
                    onClick={() => siteMutation.mutate(activeReport.id)}
                  >
                    {siteMutation.isPending ? "生成中…" : "生成老师站点"}
                  </button>
                  {siteInfo[activeReport.id] ? (
                    <a
                      className="btn btn--sm"
                      href={api.siteUrl(activeReport.id)}
                      target="_blank"
                      rel="noreferrer"
                    >
                      打开站点
                    </a>
                  ) : null}
                  <a className="btn btn--sm" href={api.crateUrl(activeReport.id)}>
                    导出复现包（zip）
                  </a>
                  <button
                    type="button"
                    className="btn btn--sm btn--ghost"
                    onClick={() => {
                      if (window.confirm(`删除报告 #${activeReport.id}？`)) deleteMutation.mutate(activeReport.id);
                    }}
                  >
                    删除
                  </button>
                </div>
                {siteMutation.error ? <ErrorBox error={siteMutation.error} /> : null}
                {siteInfo[activeReport.id] ? (
                  <div className="note">
                    站点已导出到本机文件夹：<span className="mono">{siteInfo[activeReport.id]}</span>（单文件夹、无需安装，双击 index.html 即可打开；只含上面勾选的内容）
                  </div>
                ) : null}
                <div
                  className="report-view"
                  tabIndex={0}
                  data-testid="report-preview"
                  dangerouslySetInnerHTML={{ __html: activeReport.content_html }}
                />
              </Section>
            ) : (
              <Empty>勾选运行并点「生成报告」，这里会出现中文报告预览。</Empty>
            )}

            {reports.length > 0 ? (
              <Section title="已生成报告" hint="点「查看」切换预览；批注从老师站点导出的 JSON 在这里导回">
                <div className="table-scroll">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>报告</th>
                        <th>运行</th>
                        <th>生成时间</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {reports.map((report) => (
                        <tr key={report.id}>
                          <td>
                            #{report.id} {report.title} <ConsistencyBadge kind="reports" id={report.id} />
                          </td>
                          <td>
                            {report.run_ids.map((id) => (
                              <span key={id} style={{ marginRight: 8 }}>
                                #{id} <RunCheckBadge runId={id} />
                              </span>
                            ))}
                          </td>
                          <td>{String(report.created_at).replace("T", " ").slice(0, 19)}</td>
                          <td>
                            <button
                              type="button"
                              className="btn btn--sm btn--ghost"
                              onClick={() => {
                                setActiveId(report.id);
                                navigate(`/results?report=${report.id}`);
                              }}
                            >
                              查看
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Section>
            ) : null}

            {activeReport ? (
              <Section title="老师批注" hint="从老师站点页面点「导出批注 JSON」后，把 annotations.json 在这里导回">
                <div className="toolbar" style={{ alignItems: "center", flexWrap: "wrap" }}>
                  <div style={{ minWidth: 230, flex: "0 1 280px" }}>
                    <FileDrop
                      accept=".json,application/json"
                      testId="annotations-file"
                      compact
                      file={annotFile}
                      title="拖进批注 JSON，或点击选择"
                      onFile={(file) => {
                        setAnnotFile(file);
                        importFromFile(file);
                      }}
                    />
                  </div>
                  <span className="note">或粘贴 JSON：</span>
                  <textarea
                    className="input"
                    style={{ minHeight: 60, minWidth: 320, flex: 1 }}
                    value={paste}
                    placeholder='{"annotations":[{"anchor":"方法段","text":"补样本量","author":"老师"}]}'
                    onChange={(e) => setPaste(e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn btn--sm"
                    disabled={!paste.trim() || importMutation.isPending}
                    onClick={() => importMutation.mutate({ id: activeReport.id, content: paste })}
                  >
                    导入批注
                  </button>
                </div>
                {importMutation.error ? <ErrorBox error={importMutation.error} /> : null}
                {annotationsQuery.isLoading ? <Loading rows={2} /> : null}
                {annotationsQuery.data && annotationsQuery.data.items.length > 0 ? (
                  <ul className="annot-list">
                    {annotationsQuery.data.items.map((item) => (
                      <li key={item.id}>
                        <span className="badge">{item.anchor || "全文"}</span> {item.text}
                        {item.author ? <span className="note">（{item.author}）</span> : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="note">还没有批注。</div>
                )}
              </Section>
            ) : null}
          </div>
        </div>
      </Section>
    </>
  );
}
