/** 账本：审计时间线 + 右侧差异/详情面板（Seal DS 原型 2）。 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { SealIcon } from "../components/SealIcon";

function fmtTime(ts: string): string {
  return ts ? ts.replace("T", " ").slice(5, 16) : "—";
}

export default function LedgerPage() {
  const [kind, setKind] = useState("");
  const [actor, setActor] = useState("");
  const [q, setQ] = useState("");
  const [activeId, setActiveId] = useState<number | null>(null);
  const ledger = useQuery({
    queryKey: ["seal-ledger", kind, actor, q],
    queryFn: () => api.ledger({ kind, actor, q, limit: 120 }),
  });
  const events = ledger.data?.events ?? [];
  const active = useMemo(
    () => events.find((event) => event.id === activeId) ?? events[0] ?? null,
    [events, activeId],
  );
  const kinds = useMemo(() => {
    const set = new Set<string>();
    events.forEach((event) => set.add(event.kind));
    return Array.from(set).slice(0, 14);
  }, [events]);

  return (
    <>
      <Section
        title="账本"
        hint="谁在什么时候改了什么：终稿裁决、数字绑定、运行、导入与导出都追加在这里，不可改历史"
      >
        <div className="toolbar" style={{ gap: 8, flexWrap: "wrap" }}>
          <label className="note">
            类型{" "}
            <select aria-label="按类型过滤" value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">全部</option>
              {kinds.map((item) => (
                <option key={item} value={item}>{item}</option>
              ))}
            </select>
          </label>
          <label className="note">
            谁{" "}
            <select aria-label="按操作者过滤" value={actor} onChange={(e) => setActor(e.target.value)}>
              <option value="">全部</option>
              <option value="本机用户">本机用户</option>
              <option value="user">user</option>
              <option value="claude">claude</option>
            </select>
          </label>
          <label className="note">
            搜索{" "}
            <input
              aria-label="搜索账本"
              type="search"
              value={q}
              placeholder="动作 / 实体 / 依据"
              onChange={(e) => setQ(e.target.value)}
            />
          </label>
          <span className="note mono">
            <SealIcon name="ledger" size={13} /> {ledger.data?.count ?? 0} 条
          </span>
        </div>
      </Section>

      {ledger.isLoading ? <Loading rows={5} /> : null}
      {ledger.error ? <ErrorBox error={ledger.error} /> : null}
      {ledger.data && events.length === 0 ? (
        <Empty>还没有账本记录。完成一次运行、绑定或终稿裁决后，这里会自动追加一条。</Empty>
      ) : null}

      {events.length > 0 ? (
        <div className="seal-ledger">
          <ol className="seal-timeline" data-testid="ledger-timeline">
            {events.map((event) => (
              <li key={event.id}>
                <button
                  type="button"
                  className="seal-ledger__row"
                  data-active={active?.id === event.id}
                  onClick={() => setActiveId(event.id)}
                >
                  <span className="seal-ledger__ts">{fmtTime(event.ts)}</span>
                  <span>
                    <span className="seal-ledger__kind">
                      {event.kind} · {event.action}
                    </span>
                    <br />
                    <span style={{ fontSize: 13 }}>
                      {event.summary || `实体 #${event.entity_id}`}
                    </span>
                  </span>
                  <span className="mono note">#{event.id}</span>
                </button>
              </li>
            ))}
          </ol>
          <aside className="seal-diff" data-testid="ledger-diff">
            {active ? (
              <>
                <div className="insp-label">差异 · DIFF</div>
                <div className="mono" style={{ fontSize: 12, margin: "6px 0 10px" }}>
                  #{active.id} · {active.kind}/{active.action} · {active.actor}
                </div>
                <pre>{JSON.stringify(active.detail, null, 2)}</pre>
              </>
            ) : (
              <span className="note">选择左侧一条记录查看详情。</span>
            )}
          </aside>
        </div>
      ) : null}
    </>
  );
}
