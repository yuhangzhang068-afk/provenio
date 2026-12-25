/** 人工确认流：版本族裁决（任务 1）与数字绑定待办（任务 2）。 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { navigate } from "../router";

export default function ConfirmPage() {
  const client = useQueryClient();
  const [cursor, setCursor] = useState(0);
  const proposals = useQuery({ queryKey: ["families"], queryFn: () => api.families("proposed") });

  const act = useMutation({
    mutationFn: ({ id, action }: { id: number; action: "confirm" | "reject" }) =>
      action === "confirm" ? api.confirmFamily(id) : api.rejectFamily(id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["families"] });
      void client.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  if (proposals.isLoading) return <Loading rows={4} />;
  if (proposals.error) return <ErrorBox error={proposals.error} />;

  const list = proposals.data?.proposals ?? [];
  const current = list[cursor];
  const pendingNumbers = 0;

  return (
    <>
      <Section
        title="版本裁决"
        hint={`${list.length} 个版本族提议待确认；只提议不自动改，确认后才生效`}
      >
        {current ? (
          <div className="confirm" style={{ borderColor: "var(--border-default)", background: "var(--bg-surface)" }}>
            <div className="confirm__body">
              <div className="confirm__title">{current.name}</div>
              <p className="confirm__text">判定规则：{current.rule}</p>
              <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 6 }}>
                {current.members.map((member) => (
                  <div key={member} className="result__path">
                    <b>{member === current.successor ? "终稿" : "被取代"}</b>
                    <span>{member}</span>
                  </div>
                ))}
              </div>
              <div className="confirm__actions">
                <button
                  className="btn btn--primary btn--sm"
                  type="button"
                  disabled={act.isPending}
                  onClick={() => act.mutate({ id: current.id, action: "confirm" })}
                >
                  确认取代关系
                </button>
                <button
                  className="btn btn--sm"
                  type="button"
                  disabled={act.isPending}
                  onClick={() => act.mutate({ id: current.id, action: "reject" })}
                >
                  驳回
                </button>
                <button className="btn btn--ghost btn--sm" type="button" onClick={() => navigate("/search")}>
                  去检索这个名字
                </button>
                <span className="kbd">
                  {cursor + 1} / {list.length}
                </span>
                <button
                  className="btn btn--ghost btn--sm"
                  type="button"
                  disabled={cursor === 0}
                  onClick={() => setCursor((value) => Math.max(0, value - 1))}
                >
                  上一条
                </button>
                <button
                  className="btn btn--ghost btn--sm"
                  type="button"
                  disabled={cursor >= list.length - 1}
                  onClick={() => setCursor((value) => Math.min(list.length - 1, value + 1))}
                >
                  下一条
                </button>
              </div>
            </div>
          </div>
        ) : (
          <Empty>没有待确认的版本族提议。</Empty>
        )}
      </Section>

      <Section title="数字待核验" hint="从卡片里抽出的数字，逐个人工确认">
        <div className="card card--pad">
          <div className="note">
            数字绑定在
            <button
              className="btn btn--ghost btn--sm"
              type="button"
              style={{ margin: "0 4px" }}
              onClick={() => navigate("/check/numbers")}
            >
              数字溯源
            </button>
            页里逐个完成；未绑定的数字在卡片与导出里始终保持「未核验」。
          </div>
          {pendingNumbers === 0 ? null : null}
        </div>
      </Section>
    </>
  );
}
