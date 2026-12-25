/** 文件区（S3-W12）：工作区真实文件按 全部/脚本/数据/图表/报告/临时 分类浏览，可预览脚本文本。 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { FileItemOut } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { navigate } from "../router";

const TABS: { key: string; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "script", label: "脚本" },
  { key: "data", label: "数据" },
  { key: "figure", label: "图表" },
  { key: "report", label: "报告" },
  { key: "temp", label: "临时" },
];

function fmtBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(2)} MB`;
}

export default function FilesPage() {
  const [category, setCategory] = useState("all");
  const [preview, setPreview] = useState<FileItemOut | null>(null);

  const list = useQuery({
    queryKey: ["files", category],
    queryFn: () => api.files(category),
  });
  const text = useQuery({
    queryKey: ["file-text", preview?.rel_path],
    queryFn: () => api.fileText(preview?.rel_path as string),
    enabled: Boolean(preview?.preview),
  });

  const counts = list.data?.counts ?? {};

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">文件区</h1>
          <p className="page__subtitle">
            工作区里的真实文件：脚本、数据版本、运行图件、报告站点与临时文件，按类别查看，不伪造条目。
          </p>
        </div>
        <div className="toolbar">
          <button className="btn btn--sm" type="button" onClick={() => navigate("/data")}>
            数据工作台
          </button>
          <button className="btn btn--sm" type="button" onClick={() => navigate("/executions")}>
            执行记录
          </button>
        </div>
      </div>

      <div className="files-tabs" role="tablist" aria-label="文件分类">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={category === tab.key}
            className={`files-tab${category === tab.key ? " files-tab--active" : ""}`}
            onClick={() => setCategory(tab.key)}
          >
            {tab.label}
            <span className="files-tab__count">{counts[tab.key] ?? 0}</span>
          </button>
        ))}
      </div>

      <Section
        title={TABS.find((tab) => tab.key === category)?.label ?? "全部"}
        hint={list.data ? `${list.data.count} 个文件` : undefined}
      >
        {list.isLoading ? <Loading rows={4} /> : null}
        {list.error ? <ErrorBox error={list.error} /> : null}
        {list.data && list.data.items.length === 0 ? (
          <Empty>
            {category === "all"
              ? "工作区里还没有文件。去「数据」上传一张表或去「分析」运行一次模块。"
              : "这个分类下还没有文件。"}
          </Empty>
        ) : null}
        {(list.data?.items ?? []).length > 0 ? (
          <div className="table-scroll">
            <table className="table files-table">
              <thead>
                <tr>
                  <th>分类</th>
                  <th>名称 / 路径</th>
                  <th>说明</th>
                  <th>大小</th>
                  <th>修改时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {(list.data?.items ?? []).map((item) => (
                  <tr key={item.id}>
                    <td>
                      <Badge tone="unclaimed">{item.category_label}</Badge>
                    </td>
                    <td>
                      <div className="files-name">{item.name}</div>
                      <code className="files-rel">{item.rel_path}</code>
                    </td>
                    <td>{item.detail}</td>
                    <td>{fmtBytes(item.size_bytes)}</td>
                    <td>{item.modified_at || "—"}</td>
                    <td>
                      <div className="toolbar files-actions">
                        {item.preview ? (
                          <button
                            className="btn btn--sm"
                            type="button"
                            onClick={() => setPreview(item)}
                          >
                            预览
                          </button>
                        ) : null}
                        {item.link.startsWith("/api/") ? (
                          <a className="btn btn--sm btn--ghost" href={item.link}>
                            打开文件
                          </a>
                        ) : item.link ? (
                          <button
                            className="btn btn--sm btn--ghost"
                            type="button"
                            onClick={() => navigate(item.link)}
                          >
                            打开
                          </button>
                        ) : (
                          <span className="note">{item.exists ? "—" : "文件已不在磁盘"}</span>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Section>

      {preview ? (
        <Section title={`预览：${preview.rel_path}`} hint={preview.detail}>
          <div className="toolbar" style={{ marginBottom: 8 }}>
            <button className="btn btn--sm btn--ghost" type="button" onClick={() => setPreview(null)}>
              关闭预览
            </button>
            {text.data?.truncated ? (
              <span className="note">仅显示前 200 KB，文件更大。</span>
            ) : null}
          </div>
          {text.isLoading ? <Loading rows={4} /> : null}
          {text.error ? <ErrorBox error={text.error} /> : null}
          {text.data ? <pre className="executions-code files-preview">{text.data.text}</pre> : null}
        </Section>
      ) : null}
    </div>
  );
}
