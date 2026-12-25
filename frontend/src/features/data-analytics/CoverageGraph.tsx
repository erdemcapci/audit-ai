import { BaseEdge, Background, Controls, Handle, Position, ReactFlow, useViewport, type Edge, type EdgeProps, type Node, type NodeProps, type ReactFlowInstance } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useMemo, useRef } from "react";
import { CARD_H, COLUMNS, COL_WIDTH, COL_X, MAP_WIDTH, buildMap, parseSelection, type Filter, type MapNode } from "./model";
import type { Assessment } from "./types";

type CardData = MapNode & { selected: boolean; repeat: boolean };

function Card({ data }: NodeProps<Node<CardData>>) {
  return (
    <div className={`da-node da-node-${data.kind} da-tone-${data.tone}${data.selected ? " selected" : data.repeat ? " repeat" : ""}`} style={{ width: COL_WIDTH[data.col], height: CARD_H }}>
      {data.col ? <Handle type="target" position={Position.Left} /> : null}
      {data.badge || data.num ? (
        <span className="da-node-top">
          {data.num ? <b>{data.num}</b> : null}
          {data.badge ? <span className={`badge badge-${data.tone}`}>{data.badge}</span> : null}
          {data.approval ? <span className={`badge badge-${data.approval.tone}`}>{data.approval.label}</span> : null}
          {data.warn ? <span className="badge badge-red">⚠ {data.warn}</span> : null}
        </span>
      ) : null}
      {data.tables ? (
        <span className="da-node-tables">
          {data.tables.slice(0, data.tables.length > 3 ? 2 : 3).map((name) => <span key={name} title={name}>▤ {name}</span>)}
          {data.tables.length > 3 ? <span className="muted">and {data.tables.length - 2} more</span> : null}
          {data.warn ? <span className="da-warn">⚠ {data.warn}</span> : null}
        </span>
      ) : <strong title={data.title}>{data.title}</strong>}
      {data.text ? <span className="da-node-text" title={data.text}>{data.text}</span> : null}
      {data.col < 3 ? <Handle type="source" position={Position.Right} /> : null}
    </div>
  );
}

function Lane() {
  return <div className="da-lane" />;
}

/** Column titles that stay in view while the map scrolls. */
function Heads() {
  const { x, zoom } = useViewport();
  return <div className="da-heads">{COLUMNS.map((title, i) => <span key={title} style={{ left: x + COL_X[i] * zoom }}>{title}</span>)}</div>;
}

/** Turns right after the card it leaves, so a line never runs through the cards of another row. */
function Elbow({ id, sourceX, sourceY, targetX, targetY, style }: EdgeProps) {
  return <BaseEdge id={id} path={`M ${sourceX},${sourceY} H ${sourceX + 22} V ${targetY} H ${targetX}`} style={style} />;
}

const edgeTypes = { elbow: Elbow };
const nodeTypes = { card: Card, lane: Lane };

export function CoverageGraph({ assessment, filter, search, selected, onSelect }: {
  assessment: Assessment;
  filter: Filter;
  search: string;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const map = useMemo(() => buildMap(assessment, filter, search), [assessment, filter, search]);
  const box = useRef<HTMLDivElement>(null);
  const flow = useRef<ReactFlowInstance | null>(null);
  const { itemId } = parseSelection(selected);

  // The panel covers the right side: move the map left when the clicked card would be under it, and back on closing.
  const hidden = map.nodes.some((n) => n.col >= 3 && n.select === selected);
  useEffect(() => {
    const view = flow.current?.getViewport();
    const width = box.current?.clientWidth ?? 0;
    const panel = box.current?.parentElement?.querySelector<HTMLElement>(".da-details")?.offsetWidth ?? 0;
    if (!view || (selected && !hidden)) return;
    const x = selected ? Math.min(view.x, width - panel - 32 - MAP_WIDTH * view.zoom) : Math.max(view.x, 24);
    if (x !== view.x) void flow.current?.setViewport({ ...view, x }, { duration: 200 });
  }, [selected, hidden]);

  const nodes: Node[] = useMemo(() => [
    ...map.lanes.map((l) => ({ id: `lane-${l.id}`, type: "lane", position: { x: -12, y: l.y - 10 }, data: {}, style: { width: MAP_WIDTH + 24, height: l.height + 20 }, width: MAP_WIDTH + 24, height: l.height + 20, zIndex: -1, selectable: false })),
    ...map.nodes.map((n) => ({
      id: n.id, type: "card", position: { x: COL_X[n.col], y: n.y }, width: COL_WIDTH[n.col], height: CARD_H,
      data: { ...n, selected: n.select === selected && n.kind !== "note", repeat: Boolean(itemId) && n.itemId === itemId }
    }))
  ], [map, selected, itemId]);
  const edges: Edge[] = useMemo(() => map.edges.map((e) => ({ ...e, type: "elbow", style: { stroke: "#94a3b8", strokeWidth: 1.4 } })), [map]);

  return (
    <div className="da-graph" ref={box}>
      {map.lanes.length ? null : <div className="da-graph-empty muted">No test matches.</div>}
      <ReactFlow
        key={`${filter}|${search}`}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onInit={(instance) => {
          flow.current = instance as unknown as ReactFlowInstance;
          // The four columns fill the width; a long plan scrolls down.
          const zoom = Math.min(1.1, Math.max(0.6, ((box.current?.clientWidth ?? 1200) - 48) / MAP_WIDTH));
          instance.setViewport({ x: 24, y: 56, zoom });
        }}
        nodesDraggable={false}
        nodesConnectable={false}
        onlyRenderVisibleElements
        panOnScroll
        zoomOnScroll={false}
        minZoom={0.3}
        maxZoom={1.5}
        onNodeClick={(_, node) => { if (node.type === "card") onSelect((node.data as CardData).select === selected ? null : (node.data as CardData).select); }}
        onPaneClick={() => onSelect(null)}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={24} color="#eef2f7" />
        <Controls showInteractive={false} />
        <Heads />
      </ReactFlow>
    </div>
  );
}
