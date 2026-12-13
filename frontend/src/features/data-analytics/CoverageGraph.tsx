import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps, type ReactFlowInstance } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo, useRef } from "react";
import { COLUMNS, COL_X, buildGraph, connected, type EdgeKind, type Filter, type GraphNode } from "./model";
import type { Assessment } from "./types";

type CardData = GraphNode & { state: "on" | "dim" | ""; selected: boolean };
type HeaderData = { title: string };

function Card({ data }: NodeProps<Node<CardData>>) {
  return (
    <div className={`da-node da-node-${data.kind} ${data.state ? `da-node-${data.state}` : ""}${data.selected ? " selected" : ""}`}>
      {data.kind !== "table" ? <Handle type="target" position={Position.Left} /> : null}
      <strong title={data.title}>{data.title}</strong>
      {data.subtitle ? <span className="da-node-sub" title={data.subtitle}>{data.subtitle}</span> : null}
      <span className="da-node-badges">
        {data.badges.map((b) => <span key={b.label} className={`badge badge-${b.tone}`}>{b.label}</span>)}
        {data.warn ? <span className="badge badge-red">⚠ {data.warn}</span> : null}
      </span>
      {data.kind !== "action" ? <Handle type="source" position={Position.Right} /> : null}
    </div>
  );
}

function Header({ data }: NodeProps<Node<HeaderData>>) {
  return <div className="da-col-head">{data.title}</div>;
}

const nodeTypes = { card: Card, header: Header };
const EDGE_STYLE: Record<EdgeKind, { stroke: string; dash?: string; width?: number }> = {
  data: { stroke: "#94a3b8" },
  supports: { stroke: "#16a34a", width: 1.8 },
  additional: { stroke: "#64748b" },
  requires: { stroke: "#dc2626", dash: "6 4" },
  conditional: { stroke: "#7c3aed", dash: "2 4" },
  follow_up: { stroke: "#7c3aed", dash: "2 4" },
  related: { stroke: "#94a3b8", dash: "6 4" }
};

/** Five columns, laid out automatically: data → tests → available analytics → additional procedures → information & actions. */
export function CoverageGraph({ assessment, filter, focus, selected, onSelect }: {
  assessment: Assessment;
  filter: Filter;
  focus: string | null;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const graph = useMemo(() => buildGraph(assessment, filter, focus), [assessment, filter, focus]);
  const lit = useMemo(() => connected(graph.edges, selected), [graph, selected]);
  const flow = useRef<ReactFlowInstance<Node, Edge> | null>(null);

  const nodes: Node[] = useMemo(() => [
    ...COLUMNS.map((title, col) => ({ id: `head-${col}`, type: "header", position: { x: col * COL_X, y: -56 }, data: { title }, selectable: false, draggable: false })),
    ...graph.nodes.map((n) => ({
      id: n.id, type: "card", position: { x: n.x, y: n.y },
      data: { ...n, selected: n.id === selected, state: lit ? (lit.has(n.id) ? "on" : "dim") : "" }
    }))
  ], [graph, lit, selected]);

  const edges: Edge[] = useMemo(() => graph.edges.map((e) => {
    const style = EDGE_STYLE[e.kind];
    const on = !lit || (lit.has(e.source) && lit.has(e.target));
    return {
      id: e.id, source: e.source, target: e.target,
      style: { stroke: style.stroke, strokeDasharray: style.dash, strokeWidth: (style.width ?? 1.4) + (lit && on ? 0.8 : 0), opacity: on ? 1 : 0.12 },
      markerEnd: e.kind === "data" ? undefined : { type: MarkerType.ArrowClosed, color: style.stroke, width: 14, height: 14 }
    };
  }), [graph, lit]);

  const box = useRef<HTMLDivElement>(null);
  function start(instance: ReactFlowInstance<Node, Edge>) {
    flow.current = instance;
    // Fit the five columns to the width and start at the top; a long plan scrolls down (wheel or trackpad).
    const width = box.current?.clientWidth ?? 1200;
    const zoom = Math.min(1, Math.max(0.55, (width - 32) / (COLUMNS.length * COL_X - 30)));
    instance.setViewport({ x: 16, y: 56 * zoom + 12, zoom });
  }

  return (
    <div className="da-graph" ref={box}>
      {graph.nodes.some((n) => n.kind === "test") ? null : <div className="da-graph-empty muted">No test matches this filter. Choose “All tests” to see every test.</div>}
      <ReactFlow
        key={`${filter}-${focus ?? "all"}`}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onInit={start}
        nodesDraggable={false}
        nodesConnectable={false}
        panOnScroll
        zoomOnScroll={false}
        minZoom={0.3}
        maxZoom={1.5}
        onNodeClick={(_, node) => { if (node.type === "card") onSelect(node.id === selected ? null : node.id); }}
        onPaneClick={() => onSelect(null)}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={24} color="#e2e8f0" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

export function Legend() {
  return (
    <div className="da-legend muted">
      <span><i style={{ borderColor: EDGE_STYLE.supports.stroke }} /> supports</span>
      <span><i style={{ borderColor: EDGE_STYLE.additional.stroke }} /> additional work</span>
      <span><i className="dashed" style={{ borderColor: EDGE_STYLE.requires.stroke }} /> requires</span>
      <span><i className="dotted" style={{ borderColor: EDGE_STYLE.follow_up.stroke }} /> follow-up, only if exceptions</span>
      <span><i className="dashed" style={{ borderColor: EDGE_STYLE.related.stroke }} /> related</span>
      <span>Click a box for its details. Green means possible with this data, not done.</span>
    </div>
  );
}
