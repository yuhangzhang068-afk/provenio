/** 图上圈选返修（S3-W13）：在图上拖出矩形并写一句意见，解析为绘图参数改动后重绘，保留修订史。 */

import { useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { FigureOut, FigureRevisionOut } from "../api/client";

type Box = { x0: number; y0: number; x1: number; y1: number };

const HINT =
  "支持的说法：「标题改成 我的标题」「放大标签字号」「配色改成色盲友好」「图宽改为 120 mm」「标注样本量」「标注统计方法」";

function boxStyle(box: Box) {
  return {
    left: `${box.x0}%`,
    top: `${box.y0}%`,
    width: `${Math.max(0, box.x1 - box.x0)}%`,
    height: `${Math.max(0, box.y1 - box.y0)}%`,
  };
}

function showValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function changeText(value: unknown): string {
  if (value && typeof value === "object" && "before" in (value as Record<string, unknown>)) {
    const item = value as { before?: unknown; after?: unknown };
    return `${showValue(item.before)} → ${showValue(item.after)}`;
  }
  return showValue(value);
}

function RevisionRow({ rev }: { rev: FigureRevisionOut }) {
  const changes = Object.entries(rev.changes ?? {});
  const sel = (rev.selection ?? {}) as Partial<Box>;
  return (
    <li className="revise-history__item">
      <div className="revise-history__head">
        <span>{rev.created_at}</span>
        <span>图件 #{rev.figure_id}</span>
      </div>
      <div>意见：{rev.instruction}</div>
      {sel.x0 !== undefined ? (
        <div className="note">
          框选：x {sel.x0}%–{sel.x1}%，y {sel.y0}%–{sel.y1}%
        </div>
      ) : null}
      {changes.length > 0 ? (
        <ul className="revise-history__changes">
          {changes.map(([key, value]) => (
            <li key={key}>
              {key}：{changeText(value)}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

export function FigureRevisePanel({
  figure,
  onDone,
  onClose,
}: {
  figure: FigureOut;
  onDone: () => void;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const startRef = useRef<{ x: number; y: number } | null>(null);
  const [box, setBox] = useState<Box | null>(null);
  const [instruction, setInstruction] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);

  const revisions = useQuery({
    queryKey: ["figure-revisions", figure.id],
    queryFn: () => api.figureRevisions(figure.id),
  });

  const chartOnly = figure.source === "chart";
  const imageUrl = useMemo(
    () =>
      api.figureRenderUrl(figure.id, {
        format: "svg",
        style: figure.style,
        v: (figure.revision_count ?? 0) + version,
      }),
    [figure.id, figure.style, figure.revision_count, version],
  );

  const pct = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100));
    const y = Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100));
    return { x, y };
  };

  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!chartOnly) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const p = pct(e);
    startRef.current = p;
    setBox({ x0: p.x, y0: p.y, x1: p.x, y1: p.y });
    setError("");
  };

  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const start = startRef.current;
    if (!start) return;
    const p = pct(e);
    setBox({
      x0: Math.min(start.x, p.x),
      y0: Math.min(start.y, p.y),
      x1: Math.max(start.x, p.x),
      y1: Math.max(start.y, p.y),
    });
  };

  const onUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!startRef.current) return;
    startRef.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
  };

  const submit = async () => {
    if (!instruction.trim()) {
      setError("请写一句修改意见，例如「标题改成 中文标题」或「放大标签字号」");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await api.reviseFigure(figure.id, {
        instruction: instruction.trim(),
        selection: box,
      });
      setMessage(result.message);
      setInstruction("");
      setBox(null);
      setVersion((v) => v + 1);
      queryClient.invalidateQueries({ queryKey: ["figure-revisions", figure.id] });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="revise-panel">
      <div className="revise-panel__head">
        <strong>图上圈选返修</strong>
        <button type="button" className="btn btn--sm btn--ghost" onClick={onClose}>
          收起
        </button>
      </div>
      {!chartOnly ? (
        <p className="note">
          分析运行产生的图件暂不支持图上返修（以运行目录文件为准）；请在「图件」页快速出图后另存为图件卡再返修。
        </p>
      ) : (
        <p className="note">在图上拖出要改的区域（可只框局部），再写一句修改意见。{HINT}</p>
      )}
      <div className="revise-panel__body">
        <div
          className="revise-canvas"
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          data-testid={`revise-canvas-${figure.id}`}
        >
          <img src={imageUrl} alt={figure.title} />
          {box ? <div className="revise-box" style={boxStyle(box)} /> : null}
        </div>
        <div className="revise-panel__form">
          <textarea
            className="input revise-panel__input"
            rows={3}
            placeholder="例如：标题改成 实验组体重比较，配色改成色盲友好"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            disabled={!chartOnly}
            data-testid={`revise-input-${figure.id}`}
          />
          {box ? (
            <p className="note">
              已框选：x {box.x0.toFixed(1)}%–{box.x1.toFixed(1)}%，y {box.y0.toFixed(1)}%–
              {box.y1.toFixed(1)}%
              <button type="button" className="btn btn--sm btn--ghost" onClick={() => setBox(null)}>
                清除框选
              </button>
            </p>
          ) : (
            <p className="note">未框选也可直接提交（只按文字意见修改）。</p>
          )}
          <div className="toolbar">
            <button
              type="button"
              className="btn btn--sm"
              onClick={submit}
              disabled={busy || !chartOnly}
              data-testid={`revise-submit-${figure.id}`}
            >
              {busy ? "重绘中…" : "提交返修"}
            </button>
            <span className="note">当前已保存修订 {figure.revision_count ?? 0} 次</span>
          </div>
          {message ? <div className="confirm">{message}</div> : null}
          {error ? <div className="confirm">{error}</div> : null}
        </div>
      </div>
      <div className="revise-history">
        <strong>修订历史（{(revisions.data?.items ?? []).length}）</strong>
        {revisions.isLoading ? <p className="note">加载中…</p> : null}
        {revisions.data && (revisions.data.items ?? []).length === 0 ? (
          <p className="note">还没有修订记录。</p>
        ) : null}
        <ul className="revise-history__list">
          {(revisions.data?.items ?? []).map((rev) => (
            <RevisionRow key={rev.id} rev={rev} />
          ))}
        </ul>
      </div>
    </div>
  );
}
