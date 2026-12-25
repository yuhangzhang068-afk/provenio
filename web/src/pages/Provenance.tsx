/** 溯源图（P1）：来源 → 卡片 → 同目录脚本与结果表。 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import { api } from "../api/client";
import { Empty, ErrorBox, Loading, Section } from "../components/Bits";

interface CardRow {
  card_id: number;
  title: string;
}

function toFlow(nodes: Node[], edges: Edge[]): { nodes: Node[]; edges: Edge[] } {
  return {
    nodes: nodes.map((node) => ({
      ...node,
      style: {
        borderRadius: 10,
        border: `1px solid ${node.type === "card" ? "var(--accent)" : "var(--border-default)"}`,
        background: "var(--bg-surface)",
        color: "var(--text-primary)",
        fontSize: 12,
        padding: "8px 12px",
        width: 190,
      },
    })),
    edges: edges.map((edge) => ({
      ...edge,
      style: { stroke: "var(--border-strong)", strokeWidth: 1.5 },
      markerEnd: { type: MarkerType.ArrowClosed, color: "var(--border-strong)" },
      labelStyle: { fill: "var(--text-tertiary)", fontSize: 11 },
    })),
  };
}

function Graph({ cardId }: { cardId: number }) {
  const graph = useQuery({
    queryKey: ["provenance", cardId],
    queryFn: () => api.provenance(cardId),
  });
  const flow = useMemo(() => {
    if (!graph.data) return { nodes: [], edges: [] };
    const nodes: Node[] = graph.data.nodes.map((node) => ({
      id: node.id,
      position: { x: node.type === "card" ? 320 : 0, y: node.type === "card" ? 200 : 40 },
      data: { label: `${node.label}\n${node.kind ?? node.type}` },
      type: "default",
    }));
    const edges: Edge[] = graph.data.edges.map((edge, index) => ({
      id: `${edge.source}-${edge.target}-${index}`,
      source: edge.source,
      target: edge.target,
      label: edge.label ?? undefined,
    }));
    return toFlow(nodes, edges);
  }, [graph.data]);

  if (graph.isLoading) return <Loading rows={4} />;
  if (graph.error) return <ErrorBox error={graph.error} />;

  return (
    <div className="graph" style={{ height: 460 }}>
      <ReactFlowProvider>
        <ReactFlow nodes={flow.nodes} edges={flow.edges} fitView proOptions={{ hideAttribution: true }}>
          <Background color="var(--border-subtle)" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}

export default function ProvenancePage() {
  const cards = useQuery({
    queryKey: ["cards", "list"],
    queryFn: () =>
      fetch("/api/cards?limit=100").then((r) => r.json()) as Promise<CardRow[]>,
  });
  const [cardId, setCardId] = useState<number | null>(null);

  if (cards.isLoading) return <Loading rows={3} />;
  if (cards.error) return <ErrorBox error={cards.error} />;
  const rows = cards.data ?? [];
  const active = cardId ?? rows[0]?.card_id ?? null;

  return (
    <>
      <Section title="溯源图" hint="选择一张卡片，看它的来源与同目录的脚本与结果表">
        <div className="chips" style={{ marginBottom: 12 }}>
          {rows.slice(0, 12).map((row) => (
            <button
              key={row.card_id}
              className="chip"
              type="button"
              aria-pressed={active === row.card_id}
              onClick={() => setCardId(row.card_id)}
            >
              {row.title.slice(0, 16)}
            </button>
          ))}
        </div>
        {active === null ? (
          <Empty>库里还没有卡片。</Empty>
        ) : (
          <Graph cardId={active} />
        )}
        <div className="note" style={{ marginTop: 12 }}>
          连线含义：卡片指向它的来源文件；同目录的脚本与结果表指向卡片，表示"可能产出"，属候选而非结论。
        </div>
      </Section>
    </>
  );
}
