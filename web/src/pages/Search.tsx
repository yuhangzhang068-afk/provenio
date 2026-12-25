/** 检索页：卡片与文件并列返回，文件行显示完整路径。 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { ResultCard } from "../components/ResultCard";

const FILTERS = [
  { key: "", label: "全部" },
  { key: "card", label: "卡片" },
  { key: "file", label: "文件" },
];

export default function SearchPage() {
  // 支持用 ?q=... 直接带词进入检索页（截图与外部链接都用得上）。
  const initial = new URLSearchParams(window.location.search).get("q") ?? "";
  const [input, setInput] = useState(initial);
  const [query, setQuery] = useState(initial);
  const [filter, setFilter] = useState("");

  const results = useQuery({
    queryKey: ["search", query],
    queryFn: () => api.search(query, 30),
    enabled: query.length > 0,
  });

  const visible = (results.data?.results ?? []).filter((hit) =>
    filter ? hit.result_type === filter : true,
  );

  return (
    <>
      <Section title="检索" hint="卡片与文件并列，文件结果带完整路径">
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <form
            className="searchbar"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(input.trim());
            }}
          >
            <span className="searchbar__icon" aria-hidden="true">
              ⌕
            </span>
            <input
              type="text"
              value={input}
              placeholder="搜索卡片、文件名与路径…"
              aria-label="搜索"
              onChange={(event) => setInput(event.target.value)}
            />
            <button className="btn btn--primary" type="submit">
              检索
            </button>
          </form>
          <div className="chips">
            {FILTERS.map((item) => (
              <button
                key={item.key}
                className="chip"
                type="button"
                aria-pressed={filter === item.key}
                onClick={() => setFilter(item.key)}
              >
                {item.label}
              </button>
            ))}
            {query ? <span className="section__hint">共 {visible.length} 条</span> : null}
          </div>
        </div>
      </Section>

      {results.isLoading ? <Loading rows={4} /> : null}
      {results.error ? <ErrorBox error={results.error} /> : null}
      {query && !results.isLoading && visible.length === 0 ? (
        <Empty>没有命中。换一个词试试，或先跑一次增量扫描刷新索引。</Empty>
      ) : null}
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {visible.map((hit, index) => (
          <ResultCard key={`${hit.result_type}-${hit.card_id ?? hit.asset_id}-${index}`} hit={hit} />
        ))}
      </div>
    </>
  );
}
