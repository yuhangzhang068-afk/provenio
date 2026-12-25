/** 交付包：认领范围内的资产与哈希状态（清单预览，导出在波次 E）。 */

import { useQuery } from "@tanstack/react-query";

import { Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";

interface DeliveryData {
  total: number;
  with_sha256: number;
  without_sha256: number;
  items: {
    asset_id: number;
    rel_path: string;
    kind: string;
    size: number;
    sha256: string | null;
  }[];
  basis: string;
}

export default function DeliveryPage() {
  const query = useQuery({
    queryKey: ["delivery"],
    queryFn: () => fetch("/api/delivery?limit=200").then((r) => r.json()) as Promise<DeliveryData>,
  });

  if (query.isLoading) return <Loading rows={4} />;
  if (query.error) return <ErrorBox error={query.error} />;
  const data = query.data!;

  return (
    <>
      <Section title="交付包" hint="为审稿与外包生成可复现清单与哈希">
        <div className="tiles">
          <Tile label="可打包资产" value={data.total.toLocaleString()} delta="认领范围内" />
          <Tile label="已有哈希" value={data.with_sha256.toLocaleString()} delta="可直接写进清单" />
          <Tile label="待算哈希" value={data.without_sha256.toLocaleString()} delta="导出时现算" />
          <Tile label="导出格式" value="RO-Crate" delta="波次 E 实现" />
        </div>
        <div className="note" style={{ marginTop: 12 }}>
          {data.basis}
        </div>
      </Section>

      <Section title="清单预览" hint="按相对路径排序">
        <div className="card">
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>相对路径</th>
                <th>类型</th>
                <th className="num">大小</th>
                <th>哈希</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => (
                <tr key={item.asset_id}>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{item.rel_path}</td>
                  <td>{item.kind}</td>
                  <td className="num">{item.size}</td>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
                    {item.sha256 ? `${item.sha256.slice(0, 16)}…` : "待算"}
                  </td>
                </tr>
              ))}
              {data.items.length === 0 ? (
                <tr>
                  <td colSpan={4}>
                    <Empty>认领范围内还没有资产。</Empty>
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table></div>
        </div>
      </Section>
    </>
  );
}
