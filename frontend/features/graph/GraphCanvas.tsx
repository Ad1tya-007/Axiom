"use client";

import { useMemo } from "react";
import {
  Background,
  BackgroundVariant,
  MarkerType,
  MiniMap,
  Panel,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import { Toolbar, ToolbarButton } from "@ui-sdk/react/toolbar";
import { Maximize2, Minus, Plus } from "lucide-react";
import { useReactFlow } from "@xyflow/react";
import { axiomNodeTypes } from "@/features/graph/nodeTypes";
import type { EdgeTone, Graph } from "@/lib/types";
import "@xyflow/react/dist/style.css";

const toneColor: Record<EdgeTone, string> = {
  neutral: "var(--border-strong)",
  active: "var(--signal)",
  done: "var(--status-success)",
  failed: "var(--status-error)",
};

function toFlow(graph: Graph): { nodes: Node[]; edges: Edge[] } {
  return {
    nodes: graph.nodes.map((node) => ({
      id: node.id,
      type: node.kind,
      position: node.position,
      data: node,
      draggable: false,
      ariaLabel: `${node.title}, ${node.state}`,
    })),
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: "smoothstep",
      pathOptions: { borderRadius: 12 },
      style: {
        stroke: toneColor[edge.tone],
        strokeWidth: edge.tone === "active" ? 1.6 : 1.2,
        opacity: edge.tone === "done" ? 0.65 : 1,
        strokeDasharray: edge.tone === "failed" ? "4 3" : undefined,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        width: 14,
        height: 14,
        color: toneColor[edge.tone],
      },
    })),
  };
}

export function GraphCanvas({
  graph,
  selectedId,
  onSelect,
}: {
  graph: Graph;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const flow = useMemo(() => toFlow(graph), [graph]);
  const nodes = flow.nodes.map((node) => ({ ...node, selected: node.id === selectedId }));

  return (
    <div className="graph-frame">
      <p className="graph-label sample-pill">Sample graph</p>
      <ReactFlow
        className="axiom-flow dark"
        nodes={nodes}
        edges={flow.edges}
        nodeTypes={axiomNodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2 }}
        onInit={(instance) => {
          const fit = () => instance.fitView({ padding: 0.2 });
          fit();
          requestAnimationFrame(fit);
        }}
        minZoom={0.45}
        maxZoom={1.4}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        nodesFocusable
        edgesFocusable
        panOnScroll
        selectionOnDrag={false}
        proOptions={{ hideAttribution: false }}
        deleteKeyCode={null}
        onNodeClick={(_, node) => onSelect(node.id)}
        onPaneClick={() => onSelect(null)}
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1.1} color="var(--border-subtle)" />
        <MiniMap
          pannable
          zoomable
          ariaLabel="Graph overview"
          nodeStrokeWidth={2}
          nodeColor={() => "#343b36"}
          maskColor="rgba(16, 18, 17, 0.72)"
          style={{ width: 132, height: 84 }}
        />
        <Panel position="top-right">
          <GraphTools />
        </Panel>
      </ReactFlow>
    </div>
  );
}

function GraphTools() {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  return (
    <div className="graph-toolbar">
      <Toolbar aria-label="Graph view">
        <ToolbarButton aria-label="Zoom in" onClick={() => zoomIn()}>
          <Plus aria-hidden="true" />
        </ToolbarButton>
        <ToolbarButton aria-label="Zoom out" onClick={() => zoomOut()}>
          <Minus aria-hidden="true" />
        </ToolbarButton>
        <ToolbarButton aria-label="Fit graph" onClick={() => fitView({ padding: 0.18 })}>
          <Maximize2 aria-hidden="true" />
        </ToolbarButton>
      </Toolbar>
    </div>
  );
}
