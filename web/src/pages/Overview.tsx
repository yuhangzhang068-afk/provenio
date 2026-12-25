/** 项目总览（P1）：卡片状态分布与交付物清单。 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section, StatusBadge, Tile } from "../components/Bits";
import { navigate } from "../router";

const KIND_LABEL: Record<string, string> = {
  report: "报告",
  result: "结果",
  dataset: "数据",
  script: "脚本",
  table: "表",
};

export default function OverviewPage() {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const cards = useQuery({
    queryKey: ["cards", "list"],
    queryFn: () =>
      fetch("/api/cards?limit=60").then((r) => r.json()) as Promise<
        { card_id: number; title: string; kind: string; status: string }[]
      >,
  });

  if (jobs.isLoading) return <Loading rows={4} />;
  if (jobs.error) return <ErrorBox error={jobs.error} />;
  const data = jobs.data!;

  const statusEntries = Object.entries(data.cards.by_status);

  return (
    <>
      <Section title="项目总览" hint="来自本地档案库，不写入任何原始目录">
        <div className="tiles">
          <Tile label="卡片" value={data.cards.total.toLocaleString()} delta="全部来自导入与登记" />
          <Tile label="现存资产" value={data.assets.existing.toLocaleString()} delta={`共 ${data.assets.total.toLocaleString()} 条记录`} />
          <Tile label="脚本" value={data.assets.scripts.toLocaleString()} delta="可作为上游候选" />
          <Tile label="已有哈希" value={data.assets.with_sha256.toLocaleString()} delta="交付包可直接引用" />
        </div>
      </Section>

      <Section title="状态分布" hint="按卡片状态">
        <div className="card card--pad">
          {statusEntries.length === 0 ? (
            <Empty>没有卡片。</Empty>
          ) : (
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              {statusEntries.map(([status, count]) => (
                <div key={status} className="result__path" style={{ border: "none" }}>
                  <StatusBadge status={status} />
                  <span>{count.toLocaleString()} 张</span>
                </div>
              ))}
            </div>
          )}
          <div className="note" style={{ marginTop: 12 }}>
            状态分布只反映档案库现状；被取代关系的裁决在
            <button
              className="btn btn--ghost btn--sm"
              type="button"
              style={{ margin: "0 4px" }}
              onClick={() => navigate("/check/families")}
            >
              人工确认
            </button>
            页里完成，确认后才会写入状态。
          </div>
        </div>
      </Section>

      <Section title="卡片一览" hint="真实卡片标题与类型">
        {cards.isLoading ? <Loading rows={3} /> : null}
        <div className="card">
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>标题</th>
                <th>类型</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {(cards.data ?? []).map((row) => (
                <tr
                  key={row.card_id}
                  style={{ cursor: "pointer" }}
                  onClick={() => navigate(`/card/${row.card_id}`)}
                >
                  <td>{row.title}</td>
                  <td>{KIND_LABEL[row.kind] ?? row.kind}</td>
                  <td>
                    <StatusBadge status={row.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </div>
      </Section>
    </>
  );
}
