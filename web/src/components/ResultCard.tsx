/** 检索结果卡：卡片类与文件类并列，文件类必须显示完整路径。 */

import type { SearchHit } from "../api/client";
import { navigate } from "../router";
import { StatusBadge } from "./Bits";

const KIND_LABEL: Record<string, string> = {
  card: "卡片",
  file: "文件",
  result: "结果",
  report: "报告",
  dataset: "数据",
  script: "脚本",
  table: "表",
  figure: "图",
  doc: "文档",
  raw: "原始数据",
  other: "其他",
};

export function ResultCard({ hit }: { hit: SearchHit }) {
  const isFile = hit.result_type === "file";
  return (
    <article className="result">
      <div className="result__head">
        {isFile ? (
          <span className="result__title">{hit.title}</span>
        ) : (
          <button
            className="result__title"
            type="button"
            style={{ background: "none", padding: 0, textAlign: "left" }}
            onClick={() => navigate(`/card/${hit.card_id}`)}
          >
            {hit.title}
          </button>
        )}
        <span className="result__kind">{KIND_LABEL[hit.kind ?? ""] ?? "卡片"}</span>
        {hit.status ? <StatusBadge status={hit.status} /> : null}
      </div>
      {hit.snippet ? <p className="result__snippet">{hit.snippet}</p> : null}
      {isFile && hit.path ? (
        <div className="result__path">
          <b>路径</b>
          <span>{hit.path}</span>
        </div>
      ) : null}
      <div className="result__foot">
        <span>{hit.matched_table ?? "—"}</span>
        <span>·</span>
        <span>相关度 {hit.score.toFixed(2)}</span>
        {hit.updated_at ? (
          <>
            <span>·</span>
            <span>更新于 {hit.updated_at.slice(0, 10)}</span>
          </>
        ) : null}
      </div>
    </article>
  );
}
