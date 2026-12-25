/** 待处理（PF1）：稿件数字里还没确认、已过期或被 crosscheck 判为不一致的，汇总到一页。 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { PendingResponse } from "../api/client";
import { Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";
import { navigate } from "../router";

const ACTION_LABEL: Record<string, string> = {
  confirm: "去确认来源",
  recheck: "重核来源",
  resolve_mismatch: "核对不一致",
};

const KIND_LABEL: Record<string, string> = {
  p_value: "p 值",
  percentage: "百分比",
  effect_size: "效应量",
  sample_size: "样本量",
  number: "数值",
};

const STATUS_LABEL: Record<string, string> = {
  unbound: "待确认",
  stale: "已过期",
  confirmed: "不一致",
};

function reasonOf(item: PendingResponse["items"][number]): string {
  const parts: string[] = [];
  if (item.crosscheck_verdict === "REFUTED") parts.push("crosscheck 判为不一致");
  if (item.status === "stale") parts.push(item.reason || "来源文件已变化");
  else if (item.status === "unbound") parts.push(item.reason || "还没确认来源");
  return parts.join("；") || item.reason || "待处理";
}

export default function TodoPage() {
  const pending = useQuery({ queryKey: ["pending"], queryFn: api.pending });

  if (pending.isLoading) return <Loading rows={4} />;
  if (pending.error) return <ErrorBox error={pending.error} />;

  const data = pending.data;
  if (!data) return null;
  const { counts, items } = data;

  return (
    <>
      <Section
        title="待处理"
        hint="需要你动手的稿件数字：确认来源、重核过期、处理 crosscheck 不一致"
      >
        <div className="tiles">
          <Tile
            label="待确认"
            value={counts.unbound}
            delta={`唯一匹配 ${counts.unbound_unique} · 多候选 ${counts.unbound_ambiguous} · 无来源 ${counts.unbound_no_source}`}
          />
          <Tile label="已过期" value={counts.stale} delta="确认来源后，上游文件被改过" />
          <Tile label="不一致" value={counts.mismatch} delta="crosscheck 判为 REFUTED" />
          <Tile label="合计待处理" value={data.count} delta="已确认且未过期的数字不在此列" />
        </div>
      </Section>

      <Section title="待处理清单" hint="点右侧按钮会直接打开该数字的来源面板">
        {items.length === 0 ? (
          <>
            <Empty>
              没有待处理的数字。登记稿件并确认来源后，上游文件改动或 crosscheck 不一致会出现在这里。
            </Empty>
            <button
              className="btn btn--ghost btn--sm"
              type="button"
              style={{ marginTop: 12 }}
              onClick={() => navigate("/check/numbers")}
            >
              去数字溯源
            </button>
          </>
        ) : (
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>稿件</th>
                <th>行</th>
                <th>数字</th>
                <th>类型</th>
                <th>稿件上下文</th>
                <th>原因</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.claim_id}>
                  <td>{item.manuscript_title}</td>
                  <td className="num">L{item.line}</td>
                  <td className="num">
                    <strong>{item.value_text}</strong>
                    {item.unit ? <span className="result__kind"> {item.unit}</span> : null}
                  </td>
                  <td>
                    <span className="result__kind">
                      {KIND_LABEL[item.kind] ?? item.kind}
                    </span>
                  </td>
                  <td className="result__snippet">{item.context}</td>
                  <td>
                    <span className="result__kind">
                      {STATUS_LABEL[item.status] === "不一致"
                        ? "不一致"
                        : STATUS_LABEL[item.status] ?? item.status}
                      ：{reasonOf(item)}
                    </span>
                  </td>
                  <td>
                    <button
                      className="btn btn--sm"
                      type="button"
                      onClick={() =>
                        navigate(`/check/numbers?manuscript=${item.manuscript_id}&claim=${item.claim_id}`)
                      }
                    >
                      {ACTION_LABEL[item.action] ?? "打开"}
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