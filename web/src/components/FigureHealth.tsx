/** 图件体检结果（S3-W14）：显示在图件卡上，逐项给出通过/建议/不达标与可读说明。 */

import type { FigureHealthOut } from "../api/client";

const ICON: Record<string, string> = {
  pass: "✓",
  warn: "!",
  fail: "✕",
  unknown: "?",
};

const STATUS_LABEL: Record<string, string> = {
  pass: "通过",
  warn: "建议",
  fail: "不达标",
  unknown: "无法检查",
};

export function FigureHealth({ health }: { health?: FigureHealthOut }) {
  const items = health?.items ?? [];
  const summary = health?.summary;
  if (!items.length || !summary) return null;
  const tone = summary.all_pass ? "pass" : summary.failed ? "fail" : "warn";
  return (
    <div className={`figure-health figure-health--${tone}`} data-testid="figure-health">
      <div className="figure-health__head">
        <strong>图件体检</strong>
        <span className="figure-health__summary">{summary.text}</span>
      </div>
      <ul className="figure-health__items">
        {items.map((item) => (
          <li
            key={item.key}
            className={`figure-health__item figure-health__item--${item.status}`}
            title={`${item.label}：${item.detail}${item.suggestion ? ` 建议：${item.suggestion}` : ""}`}
          >
            <span className="figure-health__icon" aria-hidden="true">
              {ICON[item.status] ?? "?"}
            </span>
            <span className="figure-health__label">{item.label}</span>
            <span className="figure-health__value">{item.value}</span>
          </li>
        ))}
      </ul>
      <details className="figure-health__more">
        <summary>查看体检详情</summary>
        <ul className="figure-health__details">
          {items.map((item) => (
            <li key={item.key}>
              <strong>
                {item.label}（{STATUS_LABEL[item.status] ?? item.status}，{item.value}）
              </strong>
              ：{item.detail}
              {item.suggestion ? <span className="note"> 建议：{item.suggestion}</span> : null}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
