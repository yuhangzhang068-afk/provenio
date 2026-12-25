/** 首页：项目数据仪表。先看到数据集、分析与图件状态与待处理事项，首屏不再是搜索框。 */

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";
import { ConsistencyBadge } from "../components/Consistency";
import { dispatchSealFocus, SealChip } from "../components/SealDS";
import { navigate } from "../router";

const BLANK_ACK_KEY = "provenio:empty-workspace-ack";

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  return value.replace("T", " ").slice(0, 16);
}

export default function Home() {
  const datasets = useQuery({ queryKey: ["datasets"], queryFn: api.datasets });
  const pending = useQuery({ queryKey: ["pending"], queryFn: api.pending });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const runs = useQuery({ queryKey: ["runs", null], queryFn: () => api.runs(null, 5) });
  const figures = useQuery({ queryKey: ["figures", "home"], queryFn: () => api.figures({ limit: 4 }) });
  const [blankAck, setBlankAck] = useState(() => {
    try {
      return window.localStorage.getItem(BLANK_ACK_KEY) === "1";
    } catch {
      return false;
    }
  });

  if (datasets.isLoading || pending.isLoading || jobs.isLoading) return <Loading rows={4} />;
  if (datasets.error) return <ErrorBox error={datasets.error} />;
  if (pending.error) return <ErrorBox error={pending.error} />;
  if (jobs.error) return <ErrorBox error={jobs.error} />;

  const datasetData = datasets.data!;
  const pendingData = pending.data!;
  const provenance = jobs.data!.jobs.find((job) => job.id === "provenance");
  const metric = (key: string) => {
    const value = provenance?.metrics.find((item) => item.key === key)?.value;
    return typeof value === "number" ? value : 0;
  };
  const recentPending = pendingData.items.slice(0, 5);
  const latestDataset = datasetData.items[0];
  const datasetSummary =
    datasetData.items.length === 0
      ? "暂无数据集"
      : `${datasetData.items.length} 个 · 最新 ${latestDataset.name}${
          latestDataset.current ? ` v${latestDataset.current.version_no}` : ""
        }`;
  const runItems = runs.data?.items ?? [];
  const latestRun = runItems[0];
  const runSummary =
    runItems.length === 0 ? "暂无运行记录" : `${runItems.length} 条 · 最近 #${latestRun.id} ${latestRun.recipe_name}`;
  const isEmptyWorkspace =
    datasetData.stats.datasets === 0 &&
    pendingData.count === 0 &&
    runItems.length === 0 &&
    (figures.data?.items.length ?? 0) === 0;
  const startBlank = () => {
    setBlankAck(true);
    try {
      window.localStorage.setItem(BLANK_ACK_KEY, "1");
    } catch {
      /* 忽略存储不可用 */
    }
  };
  const openPendingFocus = (item: (typeof recentPending)[number]) => {
    dispatchSealFocus({
      title: `第 ${item.line} 行`,
      value: item.value_text,
      status: item.status === "stale" ? "stale" : item.status === "mismatch" ? "conflict" : "unbound",
      code: String(item.claim_id).padStart(6, "0"),
      steps: [
        { label: "稿件数字", detail: item.context || item.value_text, active: true },
        { label: "状态", detail: item.status },
        { label: "打开核对", detail: "查看来源与确认", href: `/check/numbers?manuscript=${item.manuscript_id}&claim=${item.claim_id}` },
      ],
    });
  };

  return (
    <>
      <section>
        <div className="seal-home-hero">
          <div>
            <div className="insp-label">PROVENIO · 安静深色科研台账</div>
            <h1 className="section__title" style={{ margin: "6px 0 8px" }}>
              从原始数据到论文章节的五站溯源台账
            </h1>
            <span className="section__hint">
              数据 → 分析 → 图件 → 数字 → 稿件；每一处数值与图件皆可三步回到原始出处，点击待处理行即可展开证据梯。
            </span>
          </div>
          <div className="card card--pad" style={{ padding: "10px 12px" }}>
            <div className="insp-label">今日待你处理</div>
            <div className="mono" style={{ fontSize: 10, color: "var(--text-tertiary)" }}>
              待确认 {pendingData.counts.unbound} · 过期 {pendingData.counts.stale} · 不一致 {pendingData.counts.mismatch}
            </div>
            <div style={{ marginTop: 8 }}>
              {recentPending.length === 0 ? (
                <span className="note">当前没有待处理事项。</span>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {recentPending.slice(0, 2).map((item) => (
                    <div
                      key={item.claim_id}
                      className="seal-ledger__row"
                      style={{ gridTemplateColumns: "1fr auto", paddingLeft: 14 }}
                    >
                      <button
                        type="button"
                        className="seal-ledger__row-main"
                        title={item.context || item.value_text}
                        onClick={() => openPendingFocus(item)}
                      >
                        <span className="seal-pending-line" style={{ fontSize: 12 }}>
                          <strong className="mono">{item.value_text}</strong>{" "}
                          <span className="note">{item.context || item.value_text}</span>
                        </span>
                      </button>
                      <SealChip
                        code={String(item.claim_id).padStart(6, "0")}
                        status={item.status === "stale" ? "stale" : item.status === "mismatch" ? "conflict" : "unbound"}
                        onClick={() => openPendingFocus(item)}
                      />
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
        {isEmptyWorkspace && !blankAck ? (
          <div className="seal-onboarding" data-testid="sample-onboarding">
            <div className="seal-onboarding__art" aria-hidden="true">
              <svg width="34" height="34" viewBox="0 0 34 34" fill="none">
                <rect x="6" y="5" width="22" height="24" rx="4" stroke="currentColor" strokeWidth="1.5" fill="currentColor" fillOpacity="0.1" />
                <path d="M12 5V29" stroke="currentColor" strokeOpacity="0.5" strokeWidth="1.3" />
                <path d="M16 12H24M16 17H22M16 22H20" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
              </svg>
            </div>
            <div>
              <div className="seal-onboarding__label">EMPTY WORKSPACE · 空工作区</div>
              <div className="seal-onboarding__title">从上传第一张数据表开始</div>
              <p className="seal-onboarding__text">
                把 csv / tsv / xlsx 拖进数据工作台，自动画像并记录版本哈希；
                组学数据走「组学分析」：数据门禁 → OmicsFlow → crosscheck 核查 → 交付包，全程本机离线。
              </p>
            </div>
            <div className="seal-onboarding__actions">
              <button className="btn btn--primary" type="button" onClick={() => navigate("/data")}>
                去上传数据
              </button>
              <button className="btn" type="button" onClick={startBlank}>
                从空白工作区开始
              </button>
            </div>
          </div>
        ) : null}
        <div className="quick-actions">
          <button className="quick-action" type="button" onClick={() => navigate("/data")}>
            <span className="quick-action__title">＋ 上传一张表</span>
            <span className="quick-action__meta">
              拖进 csv / tsv / xlsx，立刻看到行列数、缺失与分组均衡
            </span>
          </button>
          <button className="quick-action" type="button" onClick={() => navigate("/analysis")}>
            <span className="quick-action__title">运行分析</span>
            <span className="quick-action__meta">
              选数据 → 门禁 → 调 OmicsFlow 分析 → 打开交付包
            </span>
          </button>
          <button className="quick-action" type="button" onClick={() => navigate("/figures/library")}>
            <span className="quick-action__title">图件库</span>
            <span className="quick-action__meta">
              论文 / PPT / 海报风格一键切换，按版心尺寸导出
            </span>
          </button>
        </div>
      </section>

      <Section title="项目概况">
        <div className="tiles">
          <Tile
            label="数据集"
            value={datasetData.stats.datasets}
            delta={`累计版本 ${datasetData.stats.versions} 个`}
          />
          <Tile
            label="离线存放的数据集"
            value={datasetData.stats.offline}
            delta="标记为外置盘或离线卷"
          />
          <Tile
            label="稿件数字"
            value={metric("manuscript_numbers_total")}
            delta={`已确认 ${metric("manuscript_numbers_confirmed")} · 过期 ${metric("manuscript_numbers_stale")}`}
          />
          <Tile
            label="待处理"
            value={pendingData.count}
            delta={`待确认 ${pendingData.counts.unbound} · 过期 ${pendingData.counts.stale} · 不一致 ${pendingData.counts.mismatch}`}
          />
        </div>
      </Section>

      <Section
        title="最近数据集"
        hint="点「打开」进入数据工作台查看画像与表格"
        collapsible={datasetData.items.length > 0}
        summary={datasetSummary}
      >
        {datasetData.items.length === 0 ? (
          <>
            <Empty>
              还没有数据集。把一张 csv / tsv / xlsx 拖进「数据」页，几秒内就能看到画像并生成图件。
            </Empty>
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              <button
                className="btn btn--primary btn--sm"
                type="button"
                onClick={() => navigate("/data")}
              >
                去上传数据
              </button>
            </div>
          </>
        ) : (
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>数据集</th>
                <th>当前版本</th>
                <th>形状</th>
                <th>存放位置</th>
                <th>更新时间</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {datasetData.items.slice(0, 6).map((item) => (
                <tr key={item.id}>
                  <td>
                    <strong>{item.name}</strong>{" "}
                    <ConsistencyBadge kind="datasets" id={item.id} />
                    {item.is_offline ? <span className="result__kind"> · 离线</span> : null}
                  </td>
                  <td className="mono">
                    {item.current
                      ? `v${item.current.version_no} ${item.current.format}`
                      : "—"}
                  </td>
                  <td className="num">
                    {item.current ? `${item.current.rows} 行 × ${item.current.cols} 列` : "—"}
                  </td>
                  <td>{item.storage_location || "—"}</td>
                  <td>{formatTime(item.updated_at)}</td>
                  <td>
                    <button
                      className="btn btn--sm"
                      type="button"
                      onClick={() => navigate(`/data?id=${item.id}`)}
                    >
                      打开
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
      </Section>

      <div className="split" style={{ marginTop: 16 }}>
        <Section
          title="最近分析"
          hint="点开查看结果、图与方法段"
          collapsible={runItems.length > 0}
          summary={runSummary}
        >
          {runs.data && runs.data.items.length === 0 ? (
            <Empty>
              还没有运行记录。去「组学分析」用 OmicsFlow 运行一次，结果表、图件与交付包会存档在这里。
            </Empty>
          ) : null}
          {runs.data && runs.data.items.length > 0 ? (
            <div className="dataset-list">
              {runs.data.items.map((run) => (
                <button
                  key={run.id}
                  type="button"
                  className="dataset-item"
                  onClick={() => navigate("/analysis")}
                >
                  <span className="dataset-item__name">
                    #{run.id} {run.recipe_name}{" "}
                    {run.status === "ok" ? (
                      <Badge tone="verified">成功</Badge>
                    ) : (
                      <Badge tone="discrepant">{run.status === "failed" ? "失败" : "运行中"}</Badge>
                    )}{" "}
                    <ConsistencyBadge kind="runs" id={run.id} />
                  </span>
                  <span className="dataset-item__meta">
                    {run.dataset_name} v{run.version_no ?? "?"} · {formatTime(run.created_at)} ·{" "}
                    {run.duration_ms} ms
                  </span>
                </button>
              ))}
            </div>
          ) : null}
        </Section>
        <Section title="最新图件" hint="缩略图为真实渲染结果">
          {figures.data && figures.data.items.length === 0 ? (
            <Empty>
              图件库还是空的。分析结果里的图点「存入图件库」，即可在这里按期刊版心尺寸管理与返修。
            </Empty>
          ) : null}
          {figures.data && figures.data.items.length > 0 ? (
            <div className="home-figures">
              {figures.data.items.map((fig) => (
                <button
                  key={fig.id}
                  type="button"
                  className="home-figure"
                  onClick={() => navigate("/figures/library")}
                >
                  <img src={api.figureRenderUrl(fig.id, { format: "svg", style: fig.style })} alt={fig.title} />
                  <span>
                    {fig.title} <ConsistencyBadge kind="figures" id={fig.id} />
                  </span>
                </button>
              ))}
            </div>
          ) : null}
        </Section>
      </div>

      <Section title="待处理事项" hint="来自稿件数字溯源与 crosscheck 核对">
        {recentPending.length === 0 ? (
          <Empty>没有待处理的稿件数字。</Empty>
        ) : (
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>稿件</th>
                <th>数字</th>
                <th>原因</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {recentPending.map((item) => (
                <tr key={item.claim_id}>
                  <td>{item.manuscript_title}</td>
                  <td className="num">
                    <strong>{item.value_text}</strong>
                  </td>
                  <td className="result__snippet">
                    {item.crosscheck_verdict === "REFUTED" ? "crosscheck 判为不一致；" : ""}
                    {item.reason || (item.status === "unbound" ? "还没确认来源" : item.status)}
                  </td>
                  <td>
                    <button
                      className="btn btn--sm"
                      type="button"
                      onClick={() =>
                        navigate(
                          `/check/numbers?manuscript=${item.manuscript_id}&claim=${item.claim_id}`,
                        )
                      }
                    >
                      去核对
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
      </Section>
    </>
  );
}