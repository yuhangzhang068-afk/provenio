/** 结果卡详情：状态、来源、取代关系与数字核验情况。 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { navigate } from "../router";
import { Badge, ErrorBox, Loading, Section, StatusBadge, VerifiedBadge } from "../components/Bits";

export default function CardDetailPage({ cardId }: { cardId: number }) {
  const card = useQuery({ queryKey: ["card", cardId], queryFn: () => api.card(cardId) });
  const families = useQuery({ queryKey: ["families"], queryFn: () => api.families("proposed") });

  if (card.isLoading) return <Loading rows={5} />;
  if (card.error) return <ErrorBox error={card.error} />;
  const data = card.data!;

  const related = (families.data?.proposals ?? []).filter((proposal) =>
    proposal.members.some((member) => data.source_path?.includes(member)),
  );

  return (
    <>
      <Section
        title={data.title}
        hint={
          <>
            <StatusBadge status={data.status} /> <span> · {data.kind}</span>
          </>
        }
      >
        <div className="card card--pad" style={{ gap: 12 }}>
          {data.summary ? <p className="result__snippet">{data.summary}</p> : null}
          {data.source_path ? (
            <div className="result__path">
              <b>来源</b>
              <span>{data.source_path}</span>
            </div>
          ) : null}
          <div className="result__foot">
            <span>更新于 {data.updated_at?.slice(0, 10) ?? "—"}</span>
            <span>·</span>
            <span>{data.confirmed_by_user ? "已人工确认" : "未经人工确认"}</span>
          </div>
          {related.length > 0 ? (
            <div className="note">
              涉及版本族：
              {related.map((proposal) => (
                <span key={proposal.id}>
                  {proposal.name}
                  {proposal.successor ? ` → 终稿 ${proposal.successor}` : ""}
                  （{proposal.state}）
                </span>
              ))}
              <button
                className="btn btn--sm"
                type="button"
                style={{ marginLeft: 8 }}
                onClick={() => navigate("/check/families")}
              >
                去裁决
              </button>
            </div>
          ) : null}
        </div>
      </Section>

      <Section title="数字与核验" hint={`共 ${data.numbers.length} 个抽取数字`}>
        <div className="card">
          <div className="table-scroll"><table className="table">
            <thead>
              <tr>
                <th>数值</th>
                <th>位置</th>
                <th>状态</th>
                <th>来源指针</th>
              </tr>
            </thead>
            <tbody>
              {data.numbers.map((number) => (
                <tr key={number.number_id}>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{number.value_text}</td>
                  <td style={{ color: "var(--text-tertiary)" }}>
                    字符 {number.start_pos}–{number.end_pos}
                  </td>
                  <td>
                    <VerifiedBadge verified={number.verified} />
                  </td>
                  <td>
                    {number.source_pointer ? (
                      <code style={{ fontSize: 12 }}>
                        {JSON.stringify(number.source_pointer)}
                      </code>
                    ) : (
                      <Badge tone="unverified">未绑定</Badge>
                    )}
                  </td>
                </tr>
              ))}
              {data.numbers.length === 0 ? (
                <tr>
                  <td colSpan={4} style={{ color: "var(--text-tertiary)" }}>
                    这张卡片没有抽取到数字。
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
