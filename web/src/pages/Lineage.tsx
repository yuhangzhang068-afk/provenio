/** 血缘图：数据 → 分析 → 图件 → 数字 → 稿件（@xyflow/react + dagre 分层布局，Quiet Obsidian 图形化呈现）。 */

import { useQuery } from "@tanstack/react-query";
import dagre from "dagre";
import { useMemo } from "react";
import { Background, Controls, Edge, MarkerType, Node, Position, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section } from "../components/Bits";
import { navigate } from "../router";

const KIND_META: Record<string, { label: string; color: string }> = {
  data: { label: "数据", color: "#6bb59a" },
  analysis: { label: "分析", color: "#9aa8ba" },
  figure: { label: "图件", color: "#d4a14a" },
  number: { label: "数字", color: "#c2ccd8" },
  manuscript: { label: "稿件", color: "#d4a14a" },
};

const EDGE_LABEL: Record<string, string> = {
  input: "输入",
  output: "产出",
  produced: "产出",
  plotted: "出图",
  ran: "运行",
  supports: "支撑",
  cited_in: "引用",
  derived: "派生",
};

export default function LineagePage() {
  const lineage = useQuery({ queryKey: ["lineage"], queryFn: api.lineage });
  const { nodes, edges, staleCount, conflictCount } = useMemo(() => {
    const raw = lineage.data;
    if (!raw) return { nodes: [] as Node[], edges: [] as Edge[], staleCount: 0, conflictCount: 0 };

    const statusById = new Map<string, string>();
    let stale = 0;
    let conflict = 0;
    raw.nodes.forEach((n) => {
      statusById.set(n.id, n.status ?? "");
      if (n.status === "stale") stale += 1;
      if (n.status === "conflict") conflict += 1;
    });

    const g = new dagre.graphlib.Graph();
    g.setGraph({ rankdir: "LR", nodesep: 34, ranksep: 112 });
    g.setDefaultEdgeLabel(() => ({}));
    raw.nodes.forEach((n) => g.setNode(n.id, { width: 196, height: 60 }));
    raw.edges.forEach((e) => g.setEdge(e.source, e.target));
    dagre.layout(g);

    const layoutNodes: Node[] = raw.nodes.map((n) => {
      const pos = g.node(n.id) ?? { x: 0, y: 0 };
      const meta = KIND_META[n.kind] ?? { label: n.kind, color: "#9aa8ba" };
      const isConflict = n.status === "conflict";
      const isStale = n.status === "stale";
      const accent = isConflict ? "#d95b43" : isStale ? "#d4a14a" : meta.color;

      return {
        id: n.id,
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        position: { x: pos.x - 98, y: pos.y - 30 },
        data: {
          label: (
            <div className="lineage-node" title={n.detail || n.label}>
              <div className="lineage-node__top">
                <span>{meta.label}</span>
                {isConflict ? (
                  <span className="lineage-node__status lineage-node__status--conflict">冲突</span>
                ) : isStale ? (
                  <span className="lineage-node__status lineage-node__status--stale">可能过期</span>
                ) : null}
              </div>
              <div className="lineage-node__title">{n.label}</div>
            </div>
          ),
          kind: n.kind,
          status: n.status,
          href: n.href,
          detail: n.detail,
        },
        style: {
          width: 196,
          background: "var(--raw-surface-2)",
          color: "var(--raw-text)",
          border: `1px solid ${isConflict ? "#d95b43" : isStale ? "#d4a14a" : "var(--hairline-strong)"}`,
          borderLeft: `3.5px solid ${accent}`,
          borderRadius: 10,
          padding: "8px 11px",
          boxShadow: "0 4px 14px rgb(0 0 0 / 0.22)",
          cursor: n.href ? "pointer" : "default",
        },
      };
    });

    const layoutEdges: Edge[] = raw.edges.map((e, i) => {
      const srcStatus = statusById.get(e.source);
      const tgtStatus = statusById.get(e.target);
      const isAlert = srcStatus === "conflict" || tgtStatus === "conflict" || srcStatus === "stale" || tgtStatus === "stale";
      const stroke = isAlert ? "#d95b43" : "#4b5d76";
      return {
        id: `e-${i}`,
        source: e.source,
        target: e.target,
        type: "smoothstep",
        animated: isAlert,
        label: EDGE_LABEL[e.kind] ?? e.kind,
        markerEnd: { type: MarkerType.ArrowClosed, color: stroke, width: 14, height: 14 },
        style: {
          stroke,
          strokeWidth: isAlert ? 1.8 : 1.35,
          strokeDasharray: isAlert ? "5 4" : undefined,
        },
        labelStyle: {
          fontSize: 10,
          fontFamily: "var(--font-mono)",
          fill: isAlert ? "#ed8672" : "var(--raw-text-3)",
        },
        labelBgStyle: {
          fill: "var(--raw-surface)",
          fillOpacity: 0.9,
        },
        labelBgPadding: [4, 2] as [number, number],
        labelBgBorderRadius: 4,
      };
    });

    return { nodes: layoutNodes, edges: layoutEdges, staleCount: stale, conflictCount: conflict };
  }, [lineage.data]);

  return (
    <Section
      title="血缘图"
      hint="数据 → 分析 → 图件 → 稿件数字 → 稿件；实线为正常血缘，朱红虚线为过期或冲突传播路径；点击节点跳转来源"
    >
      {lineage.isLoading ? <Loading rows={4} /> : null}
      {lineage.error ? <ErrorBox error={lineage.error} /> : null}
      {lineage.data && lineage.data.nodes.length === 0 ? (
        <Empty variant="lineage" title="尚无血缘脉络">
          登记一份数据集、执行一次分析或绑定稿件数字后，Provenio 会自动绘制从原始数据到论文章节的完整依赖图。
        </Empty>
      ) : null}
      {lineage.data && lineage.data.nodes.length > 0 ? (
        <>
          <div className="lineage-legend">
            {Object.entries(KIND_META).map(([kind, meta]) => (
              <span key={kind} className="lineage-legend__item mono">
                <span className="lineage-legend__swatch" style={{ background: meta.color }} />
                {meta.label} · {lineage.data.nodes.filter((n) => n.kind === kind).length}
              </span>
            ))}
            <span className="lineage-legend__item mono" style={{ marginLeft: "auto" }}>
              共 {lineage.data.counts.nodes} 节点 / {lineage.data.counts.edges} 条边
              {staleCount > 0 ? ` · 过期 ${staleCount}` : ""}
              {conflictCount > 0 ? ` · 冲突 ${conflictCount}` : ""}
            </span>
          </div>
          <div data-testid="lineage-flow" className="lineage-stage">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              fitView
              fitViewOptions={{ padding: 0.24 }}
              nodesDraggable={false}
              onNodeClick={(_evt, node) => {
                const href = (node.data as { href?: string })?.href;
                if (href) navigate(href);
              }}
              proOptions={{ hideAttribution: true }}
            >
              <Background gap={26} size={1} color="var(--hairline)" />
              <Controls position="top-right" showInteractive={false} />
            </ReactFlow>
          </div>
        </>
      ) : null}
    </Section>
  );
}
