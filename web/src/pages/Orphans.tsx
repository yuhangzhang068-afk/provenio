/** 孤儿与过期：没人认领的文件、上游变动导致的下游过期候选。 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";

export default function OrphansPage() {
  const orphans = useQuery({ queryKey: ["orphans"], queryFn: () => api.orphans(80) });
  const stale = useQuery({ queryKey: ["stale"], queryFn: () => api.stale(40) });

  if (orphans.isLoading) return <Loading rows={5} />;
  if (orphans.error) return <ErrorBox error={orphans.error} />;

  const orphanData = orphans.data!;
  const staleData = stale.data;

  return (
    <>
      <Section title="孤儿与过期" hint="Spotlight 与 grep 算不出来的两类事实">
        <div className="tiles">
          <Tile
            label="未认领资产"
            value={orphanData.total.toLocaleString()}
            delta="路径口径：没有任何卡片指向它所在目录"
          />
          <Tile
            label="过期候选"
            value={(staleData?.total ?? 0).toLocaleString()}
            delta="上游脚本比卡片更新时间晚"
          />
          <Tile label="已不在" value="—" delta="外置卷离线时保留历史资产" />
          <Tile label="口径" value="两种" delta="关联表口径 + 路径口径并列" />
        </div>
        <div className="note" style={{ marginTop: 12 }}>
          {orphanData.basis}
        </div>
      </Section>

      <Section title="未认领资产" hint="按最近修改排序">
        <div className="card">
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>相对路径</th>
                <th>类型</th>
                <th className="num">大小</th>
                <th>修改时间</th>
              </tr>
            </thead>
            <tbody>
              {orphanData.items.map((item) => (
                <tr key={item.asset_id}>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{item.rel_path}</td>
                  <td>{item.kind}</td>
                  <td className="num">{item.size}</td>
                  <td>{new Date(item.mtime * 1000).toISOString().slice(0, 10)}</td>
                </tr>
              ))}
              {orphanData.items.length === 0 ? (
                <tr>
                  <td colSpan={4}>
                    <Empty>没有未认领资产。</Empty>
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table></div>
        </div>
      </Section>

      <Section title="过期候选" hint="依据同目录脚本或结果表的修改时间">
        {stale.isLoading ? <Loading rows={3} /> : null}
        {stale.error ? <ErrorBox error={stale.error} /> : null}
        {staleData ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {staleData.items.map((item) => (
              <div key={item.card_id} className="card card--pad">
                <div className="result__head">
                  <span className="result__title">{item.title}</span>
                </div>
                <div className="note">{item.reason}</div>
                <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 6 }}>
                  {(item.newer_inputs as { rel_path?: string; kind?: string }[]).map((row) => (
                    <div key={row.rel_path} className="result__path">
                      <b>{row.kind ?? ""}</b>
                      <span>{row.rel_path ?? ""}</span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
            {staleData.items.length === 0 ? <Empty>没有过期候选。</Empty> : null}
            <div className="note">{staleData.basis}</div>
          </div>
        ) : null}
      </Section>
    </>
  );
}
