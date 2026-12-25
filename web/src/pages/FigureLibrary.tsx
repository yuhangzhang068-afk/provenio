/** 图件库（PW-W3）：检索图件卡、切换论文 / PPT / 海报风格、重绘导出、对比两张图。 */

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { FigureOut } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { ConsistencyBadge } from "../components/Consistency";
import { RunCheckBadge } from "../components/RunCheckBadge";
import { FigureRevisePanel } from "../components/FigureRevisePanel";
import { FigureHealth } from "../components/FigureHealth";
import { navigate } from "../router";

const STYLES = [
  { key: "paper", label: "论文" },
  { key: "ppt", label: "PPT" },
  { key: "poster", label: "海报" },
];

const CHART_LABELS: Record<string, string> = {
  box: "箱线图",
  violin: "小提琴图",
  bar: "柱状图",
  scatter: "散点图",
  heatmap: "热图",
  volcano: "火山图",
};

function styleLabel(key: string): string {
  return STYLES.find((item) => item.key === key)?.label ?? key;
}

function specSummary(figure: FigureOut): string {
  const spec = (figure.spec ?? {}) as { chart?: string; x?: string | null; y?: string[] };
  if (figure.source === "run") {
    return `${figure.recipe_name || "分析运行"} 图件`;
  }
  const y = Array.isArray(spec.y) ? spec.y.join("、") : "";
  return `${CHART_LABELS[spec.chart ?? ""] ?? "图件"} · X=${spec.x ?? "—"} · Y=${y || "—"}`;
}

function FigureCard({
  figure,
  onStyle,
  onDelete,
  onCompare,
  compared,
  editTitle,
  onRename,
  onEditToggle,
  revising,
  onReviseToggle,
  onChanged,
}: {
  figure: FigureOut;
  onStyle: (style: string) => void;
  onDelete: () => void;
  onCompare: () => void;
  compared: boolean;
  editTitle: boolean;
  onRename: (title: string) => void;
  onEditToggle: () => void;
  revising: boolean;
  onReviseToggle: () => void;
  onChanged: () => void;
}) {
  const [draft, setDraft] = useState(figure.title);
  return (
    <figure className={revising ? "figure-card figure-card--revising" : "figure-card"}>
      <div className="figure-card__preview">
        <img
          src={api.figureRenderUrl(figure.id, { format: "svg", style: figure.style })}
          alt={figure.title}
        />
      </div>
      <figcaption className="figure-card__meta">
        {editTitle ? (
          <span className="figure-card__rename">
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && draft.trim()) onRename(draft.trim());
              }}
            />
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => draft.trim() && onRename(draft.trim())}
            >
              保存
            </button>
          </span>
        ) : (
          <strong className="figure-card__title">{figure.title}</strong>
        )}
        <span className="figure-card__sub">
          <ConsistencyBadge kind="figures" id={figure.id} />
          {figure.source === "run" ? (
            <>
              <Badge tone="verified">分析运行</Badge>
              <RunCheckBadge runId={figure.run_id} />
            </>
          ) : (
            <Badge tone="draft">快速出图</Badge>
          )}{" "}
          {specSummary(figure)}
          {figure.dataset_name ? ` · ${figure.dataset_name}` : ""}
          {figure.note ? ` · ${figure.note}` : ""}
          {figure.revision_count ? ` · 已修订 ${figure.revision_count} 次` : ""}
        </span>
        <FigureHealth health={figure.health} />
        <span className="figure-card__actions">
          {STYLES.map((style) => (
            <button
              key={style.key}
              type="button"
              className="chip chip--sm"
              aria-pressed={figure.style === style.key}
              onClick={() => onStyle(style.key)}
            >
              {style.label}
            </button>
          ))}
        </span>
        <span className="figure-card__actions">
          {(["svg", "pdf", "png"] as const).map((fmt) => (
            <a
              key={fmt}
              className="btn btn--sm btn--ghost"
              href={api.figureRenderUrl(figure.id, {
                format: fmt,
                style: figure.style,
                download: true,
              })}
              download
            >
              {fmt.toUpperCase()}
            </a>
          ))}
          <button
            type="button"
            className="chip chip--sm"
            aria-pressed={compared}
            onClick={onCompare}
          >
            {compared ? "取消对比" : "对比"}
          </button>
          <button
            type="button"
            className="chip chip--sm"
            aria-pressed={revising}
            onClick={onReviseToggle}
          >
            圈选返修
          </button>
          <button type="button" className="btn btn--sm btn--ghost" onClick={onEditToggle}>
            改名
          </button>
          <button type="button" className="btn btn--sm btn--ghost" onClick={onDelete}>
            删除
          </button>
        </span>
        {revising ? (
          <FigureRevisePanel figure={figure} onClose={onReviseToggle} onDone={onChanged} />
        ) : null}
      </figcaption>
    </figure>
  );
}

export default function FigureLibraryPage() {
  const queryClient = useQueryClient();
  const [searchText, setSearchText] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [styleFilter, setStyleFilter] = useState("");
  const [compareIds, setCompareIds] = useState<number[]>([]);
  const [compareStyle, setCompareStyle] = useState("paper");
  const [editId, setEditId] = useState<number | null>(null);
  const [reviseId, setReviseId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const figures = useQuery({
    queryKey: ["figures", appliedQuery, styleFilter],
    queryFn: () =>
      api.figures({ query: appliedQuery || undefined, style: styleFilter || undefined }),
  });
  const styles = useQuery({ queryKey: ["styles"], queryFn: api.styles });

  const items = figures.data?.items ?? [];
  const compared = useMemo(
    () => compareIds.map((id) => items.find((item) => item.id === id)).filter(Boolean) as FigureOut[],
    [compareIds, items],
  );

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["figures"] });
    queryClient.invalidateQueries({ queryKey: ["consistency-status"] });
  };

  const changeStyle = async (figure: FigureOut, style: string) => {
    setError(null);
    try {
      await api.updateFigure(figure.id, { style });
      invalidate();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const rename = async (figure: FigureOut, title: string) => {
    setError(null);
    try {
      await api.updateFigure(figure.id, { title });
      setEditId(null);
      invalidate();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const remove = async (figure: FigureOut) => {
    setError(null);
    try {
      await api.deleteFigure(figure.id);
      setCompareIds((prev) => prev.filter((id) => id !== figure.id));
      invalidate();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const toggleCompare = (id: number) => {
    setCompareIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev.slice(-1), id],
    );
  };

  return (
    <>
      <Section
        title="图件库"
        hint="每张图对应数据集与参数；换风格即时重绘，按论文 / PPT / 海报版心导出"
      >
        <div className="toolbar">
          <form
            className="toolbar"
            onSubmit={(e) => {
              e.preventDefault();
              setAppliedQuery(searchText.trim());
            }}
          >
            <input
              className="input"
              type="text"
              placeholder="按标题、备注或图件名检索"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
            />
            <button type="submit" className="btn btn--sm">
              检索
            </button>
          </form>
          <label className="field field--inline">
            <span className="field__label">风格</span>
            <select value={styleFilter} onChange={(e) => setStyleFilter(e.target.value)}>
              <option value="">全部</option>
              {(styles.data?.items ?? []).map((style) => (
                <option key={style.key} value={style.key}>
                  {style.label}（版心 {style.width_mm} mm）
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn btn--sm btn--ghost"
            onClick={() => navigate("/figures")}
          >
            去快速出图保存新图
          </button>
        </div>
        <p className="note" style={{ marginTop: 8 }}>
          {figures.data ? `共 ${figures.data.count} 张图件` : ""}
          {compareIds.length > 0 && compareIds.length < 2 ? " · 再选一张图进行对比" : ""}
        </p>
        {error ? <div className="confirm">{error}</div> : null}
      </Section>

      {compared.length === 2 ? (
        <Section title="对比" hint="同一风格下并排比较两张图">
          <div className="toolbar">
            <span className="field__label">对比风格</span>
            <div className="segmented">
              {STYLES.map((style) => (
                <button
                  key={style.key}
                  type="button"
                  className="segmented__item"
                  aria-pressed={compareStyle === style.key}
                  onClick={() => setCompareStyle(style.key)}
                >
                  {style.label}
                </button>
              ))}
            </div>
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setCompareIds([])}>
              清空对比
            </button>
          </div>
          <div className="compare-grid">
            {compared.map((figure) => (
              <div key={figure.id} className="figure-card">
                <div className="figure-card__preview">
                  <img
                    src={api.figureRenderUrl(figure.id, { format: "svg", style: compareStyle })}
                    alt={figure.title}
                  />
                </div>
                <p className="note">
                  {figure.title} · {styleLabel(compareStyle)}
                </p>
              </div>
            ))}
          </div>
        </Section>
      ) : null}

      <Section title="全部图件">
        {figures.isLoading ? <Loading rows={4} /> : null}
        {figures.error ? <ErrorBox error={figures.error} /> : null}
        {figures.data && items.length === 0 ? (
          <Empty>
            还没有图件。到「图件」页调好一张图点「存入图件库」，或在「分析」页运行模块后把结果图存入图件库。
          </Empty>
        ) : null}
        <div className="figure-grid">
          {items.map((figure) => (
            <FigureCard
              key={figure.id}
              figure={figure}
              compared={compareIds.includes(figure.id)}
              editTitle={editId === figure.id}
              onStyle={(style) => changeStyle(figure, style)}
              onDelete={() => remove(figure)}
              onCompare={() => toggleCompare(figure.id)}
              onRename={(title) => rename(figure, title)}
              onEditToggle={() => setEditId((prev) => (prev === figure.id ? null : figure.id))}
              revising={reviseId === figure.id}
              onReviseToggle={() => setReviseId((prev) => (prev === figure.id ? null : figure.id))}
              onChanged={invalidate}
            />
          ))}
        </div>
      </Section>
    </>
  );
}