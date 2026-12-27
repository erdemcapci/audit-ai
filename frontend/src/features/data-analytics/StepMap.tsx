import { Background, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";
import { STEP_H, STEP_W, plural, stepMap, type StepNode } from "./executionModel";
import type { Workflow } from "./executionTypes";

type CardData = StepNode & { selected: boolean };
const TONE = { data: "neutral", step: "blue", result: "purple" } as const;

function Card({ data }: NodeProps<Node<CardData>>) {
  return (
    <div className={`da-node da-node-${data.kind} da-tone-${TONE[data.kind]}${data.selected ? " selected" : ""}`} style={{ width: STEP_W, height: STEP_H }}>
      {data.kind === "data" ? null : <Handle type="target" position={Position.Left} />}
      <span className="da-node-top">
        <span className="da-id">{data.label}</span>
        {data.uses ? <span className="muted">uses {data.uses}</span> : null}
        {data.kind === "result" ? <span className="badge badge-purple">Result</span> : null}
        {data.mark ? <span className="badge badge-amber">{data.mark}</span> : null}
        {data.count === null ? null : <b>{plural(data.count, "row")}</b>}
      </span>
      <strong title={data.title}>{data.kind === "data" ? `▤ ${data.title}` : data.title}</strong>
      {data.text ? <span className="da-node-text" title={data.text}>{data.text}</span> : null}
      {data.kind === "result" ? null : <Handle type="source" position={Position.Right} />}
    </div>
  );
}

const nodeTypes = { card: Card };

/** The steps from the tables to the result. Row counts appear once the steps have run. */
export function StepMap({ workflow, counts, before, selected, onSelect }: {
  workflow: Workflow;
  counts?: Record<string, number>;
  before?: Workflow | null;
  selected: string;
  onSelect: (step: string) => void;
}) {
  const map = useMemo(() => stepMap(workflow, counts, before), [workflow, counts, before]);
  const nodes: Node[] = map.nodes.map((n) => ({ id: n.id, type: "card", position: { x: n.x, y: n.y }, width: STEP_W, height: STEP_H, data: { ...n, selected: n.id === selected } }));
  const edges: Edge[] = map.edges.map((e) => ({ ...e, type: "smoothstep", style: { stroke: "#94a3b8", strokeWidth: 1.4 } }));
  return (
    <div className="da-graph da-steps" style={{ height: Math.min(460, map.height + 56) }}>
      <ReactFlow key={workflow.hash} nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.08, maxZoom: 1 }} nodesDraggable={false} nodesConnectable={false}
        zoomOnScroll={false} preventScrolling={false} minZoom={0.3} maxZoom={1.5} proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => onSelect((node.data as CardData).kind === "data" || node.id === selected ? "" : node.id)} onPaneClick={() => onSelect("")}>
        <Background gap={24} color="#eef2f7" />
      </ReactFlow>
    </div>
  );
}
