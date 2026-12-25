/** 执行记录页（S3-W12）：任务编号、参数、输入哈希、退出码、耗时、产物清单与脚本快照。 */

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";
import { navigate, useHashQuery } from "../router";

function fmtBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(2)} MB`;
}

function fmtDuration(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
  return `${ms} ms`;
}

export default function ExecutionsPage() {
  const query = useHashQuery();
  const initialId = query.get("id") ? Number(query.get("id")) : null;
  const [selectedId, setSelectedId] = useState<number | null>(
    initialId && Number.isFinite(initialId) ? initialId : null,
  );
  const [cmpLeft, setCmpLeft] = useState<number | null>(null);
  const [cmpRight, setCmpRight] = useState<number | null>(null);

  const list = useQuery({ queryKey: ["executions"], queryFn: () => api.executions(50) });
  const runItems = list.data?.items ?? [];
  const effLeft = cmpLeft ?? runItems[runItems.length - 1]?.id ?? null;
  const effRight = cmpRight ?? runItems[0]?.id ?? null;
  const compare = useQuery({
    queryKey: ["run-compare-s6", effLeft, effRight],
    queryFn: () => api.runCompare(effLeft as number, effRight as number),
    enabled: effLeft !== null && effRight !== null && effLeft !== effRight,
  });
  const detail = useQuery({
    queryKey: ["execution", selectedId],
    queryFn: () => api.execution(selectedId as number),
    enabled: selectedId !== null,
  });

  useEffect(() => {
    if (selectedId === null && list.data && list.data.items.length > 0) {
      setSelectedId(list.data.items[0].id);
    }
  }, [list.data, selectedId]);

  const data = detail.data;
  const execution = data?.execution;
  const run = data?.run;

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">执行记录</h1>
          <p className="page__subtitle">
            每次分析运行的参数、输入哈希、退出码、耗时、脚本快照与产物都在这里。
          </p>
        </div>
        <div className="toolbar">
          <button className="btn btn--sm" type="button" onClick={() => navigate("/analysis")}>
            返回分析
          </button>
          <button className="btn btn--sm" type="button" onClick={() => navigate("/files")}>
            文件区
          </button>
        </div>
      </div>

      {runItems.length >= 2 ? (
        <Section title="运行对比" hint="选两次运行，逐项比较参数、摘要指标与产物差异">
          <div className="toolbar" style={{ gap: 8, marginBottom: 8 }}>
            <label className="field">
              <span className="field__label">左（基线）</span>
              <select value={effLeft ?? ""} onChange={(e) => setCmpLeft(Number(e.target.value))} data-testid="run-compare-left">
                {runItems.map((r) => <option key={r.id} value={r.id}>#{r.id} {r.recipe_name}</option>)}
              </select>
            </label>
            <label className="field">
              <span className="field__label">右（对照）</span>
              <select value={effRight ?? ""} onChange={(e) => setCmpRight(Number(e.target.value))} data-testid="run-compare-right">
                {runItems.map((r) => <option key={r.id} value={r.id}>#{r.id} {r.recipe_name}</option>)}
              </select>
            </label>
          </div>
          {effLeft === effRight ? <div className="note">左右选择了同一次运行，请换一次。</div> : null}
          {compare.error ? <ErrorBox error={compare.error} /> : null}
          {compare.data && effLeft !== effRight ? (
            <div data-testid="run-compare-result" className="table-wrap">
              <div className="note mono" style={{ marginBottom: 6 }}>不同 {compare.data.different} 项 · 相同 {compare.data.same} 项</div>
              <table className="table">
                <thead><tr><th>字段</th><th>左</th><th>右</th><th>结论</th></tr></thead>
                <tbody>
                  {compare.data.rows.map((row) => (
                    <tr key={row.field} style={row.same ? undefined : { background: "rgba(242,169,59,0.08)" }}>
                      <td className="mono">{row.field}</td>
                      <td className="mono">{typeof row.left === "object" ? JSON.stringify(row.left) : String(row.left ?? "—")}</td>
                      <td className="mono">{typeof row.right === "object" ? JSON.stringify(row.right) : String(row.right ?? "—")}</td>
                      <td><Badge tone={row.same ? "draft" : "warn"}>{row.same ? "相同" : "不同"}</Badge></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Section>
      ) : null}

      <div className="data-layout executions-layout">
        <div className="data-side">
          <Section title="运行列表" hint={list.data ? `${list.data.count} 条` : undefined}>
            {list.isLoading ? <Loading rows={3} /> : null}
            {list.error ? <ErrorBox error={list.error} /> : null}
            {list.data && list.data.items.length === 0 ? (
              <Empty>还没有运行记录。去「组学分析」用 OmicsFlow 运行一次分析。</Empty>
            ) : null}
            <div className="dataset-list">
              {(list.data?.items ?? []).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="dataset-item"
                  aria-current={selectedId === item.id}
                  onClick={() => {
                    setSelectedId(item.id);
                  }}
                >
                  <span className="dataset-item__name">
                    #{item.id} {item.recipe_name}{" "}
                    {item.status === "ok" ? (
                      <Badge tone="verified">成功</Badge>
                    ) : (
                      <Badge tone={item.status === "failed" ? "discrepant" : "draft"}>
                        {item.status === "failed" ? "失败" : "运行中"}
                      </Badge>
                    )}
                  </span>
                  <span className="dataset-item__meta">
                    退出码 {item.exit_code} · {fmtDuration(item.duration_ms)} · 输入{" "}
                    {item.input_sha256 ? `${item.input_sha256.slice(0, 10)}…` : "—"}
                  </span>
                  <span className="dataset-item__meta">
                    {item.table_count} 表 · {item.figure_count} 图 · {item.artifact_count} 产物 ·{" "}
                    {item.created_at}
                  </span>
                </button>
              ))}
            </div>
          </Section>
        </div>

        <div className="data-main">
          {selectedId === null ? (
            <Section title="执行详情">
              <Empty>从左侧选一条运行查看详情。</Empty>
            </Section>
          ) : null}
          {detail.isLoading ? <Loading rows={5} /> : null}
          {detail.error ? <ErrorBox error={detail.error} /> : null}
          {run && execution ? (
            <>
              <Section
                title={`运行 #${run.id}：${run.recipe_name}`}
                hint={
                  <>
                    {run.status === "ok" ? (
                      <Badge tone="verified">成功</Badge>
                    ) : (
                      <Badge tone="discrepant">失败</Badge>
                    )}{" "}
                    {run.created_at}
                  </>
                }
              >
                <div className="tiles tiles--four">
                  <Tile label="退出码" value={execution.exit_code} />
                  <Tile label="耗时" value={fmtDuration(run.duration_ms)} />
                  <Tile label="数据集" value={`${run.dataset_name || `#${run.dataset_id}`} v${run.version_no ?? "?"}`} />
                  <Tile
                    label="产物"
                    value={`${data?.artifacts?.length ?? 0} 个`}
                    delta={`${run.tables?.length ?? 0} 表 · ${run.figures?.length ?? 0} 图`}
                  />
                </div>
                {run.error ? <p className="note executions-error">失败原因：{run.error}</p> : null}
              </Section>

              <Section title="输入与参数">
                <div className="executions-kv">
                  <span className="executions-kv__k">输入哈希（sha256）</span>
                  <code className="executions-kv__v">{run.input_sha256 || "—"}</code>
                  <span className="executions-kv__k">数据集版本</span>
                  <code className="executions-kv__v">
                    #{run.dataset_id} v{run.version_no ?? "?"}（版本 id {run.dataset_version_id ?? "?"}）
                  </code>
                  <span className="executions-kv__k">开始 / 完成</span>
                  <code className="executions-kv__v">
                    {run.created_at} → {run.finished_at || "—"}
                  </code>
                </div>
                <h3 className="executions-subtitle">参数（params）</h3>
                <pre className="executions-code">
                  {JSON.stringify(run.params ?? {}, null, 2)}
                </pre>
              </Section>

              <Section
                title="脚本与命令"
                hint={
                  execution.legacy
                    ? "旧运行（迁移 13 之前）未记录脚本快照"
                    : execution.script_kind === "script"
                      ? "自定义脚本快照（运行当时）"
                      : "内置模块运行命令"
                }
              >
                {execution.legacy ? (
                  <p className="note executions-legacy">
                    这条运行早于迁移 13，没有保存退出码与脚本快照；退出码由运行状态推断。
                  </p>
                ) : null}
                {execution.script ? (
                  <pre className="executions-code">{execution.script}</pre>
                ) : (
                  <Empty>这条运行没有脚本快照。</Empty>
                )}
                {(execution.command?.length ?? 0) > 0 &&
                execution.command?.join(" ") !== execution.script ? (
                  <>
                    <h3 className="executions-subtitle">命令（路径已替换为占位符）</h3>
                    <pre className="executions-code">{execution.command?.join(" ")}</pre>
                  </>
                ) : null}
                {execution.stdout_tail ? (
                  <>
                    <h3 className="executions-subtitle">标准输出（尾部）</h3>
                    <pre className="executions-code">{execution.stdout_tail}</pre>
                  </>
                ) : null}
                {execution.stderr_tail ? (
                  <>
                    <h3 className="executions-subtitle">标准错误（尾部）</h3>
                    <pre className="executions-code">{execution.stderr_tail}</pre>
                  </>
                ) : null}
              </Section>

              <Section
                title="产物清单"
                hint={
                  data
                    ? Object.entries(data?.artifact_counts ?? {})
                        .map(([kind, count]) => `${kind} ${count}`)
                        .join(" · ")
                    : undefined
                }
              >
                {(data?.artifacts?.length ?? 0) === 0 ? (
                  <Empty>这次运行没有在 runs/{run.id}/ 下留下文件。</Empty>
                ) : (
                  <div className="table-scroll">
                    <table className="table">
                      <thead>
                        <tr>
                          <th>类型</th>
                          <th>文件</th>
                          <th>大小</th>
                          <th>修改时间</th>
                          <th>下载</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(data?.artifacts ?? []).map((item) => (
                          <tr key={item.rel_path}>
                            <td>{item.kind}</td>
                            <td>
                              <code>{item.rel_path}</code>
                            </td>
                            <td>{fmtBytes(item.size_bytes)}</td>
                            <td>{item.modified_at}</td>
                            <td>
                              <a className="btn btn--sm btn--ghost" href={item.link} download>
                                下载
                              </a>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Section>

              {run.methods ? (
                <Section title="方法学段落">
                  <p className="note">{run.methods}</p>
                </Section>
              ) : null}
              {(run.warnings?.length ?? 0) > 0 ? (
                <Section title="提示">
                  <ul>
                    {(run.warnings ?? []).map((warning, index) => (
                      <li key={index}>{warning}</li>
                    ))}
                  </ul>
                </Section>
              ) : null}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
