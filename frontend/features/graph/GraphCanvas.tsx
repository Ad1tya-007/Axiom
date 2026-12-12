"use client";

import { useMemo, useState } from "react";
import {
  Background,
  BackgroundVariant,
  MarkerType,
  MiniMap,
  Panel,
  ReactFlow,
  type Edge,
  type Node,
  type OnNodesChange,
} from "@xyflow/react";
import { Toolbar, ToolbarButton } from "@ui-sdk/react/toolbar";
import { LocateFixed, Maximize2, Minus, Plus, RotateCcw } from "lucide-react";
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

function toFlow(
  graph: Graph,
  positions: Record<string, { x: number; y: number }>,
): { nodes: Node[]; edges: Edge[] } {
  return {
    nodes: graph.nodes.map((node) => ({
      id: node.id,
      type: node.kind,
      position: positions[node.id] ?? node.position,
      data: node,
      draggable: true,
      ariaLabel: `${node.title}, ${node.state}`,
    })),
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: "smoothstep",
      animated: edge.tone === "active",
      pathOptions: { borderRadius: 16 },
      style: {
        stroke: toneColor[edge.tone],
        strokeWidth: edge.tone === "active" ? 2 : 1.4,
        opacity: edge.tone === "done" ? 0.78 : 1,
        strokeDasharray: edge.tone === "failed" ? "5 4" : undefined,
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
  const [dragState, setDragState] = useState<{
    runId: string;
    positions: Record<string, { x: number; y: number }>;
  }>({ runId: graph.runId, positions: {} });
  const [layoutEpoch, setLayoutEpoch] = useState(0);

  const positions = useMemo(
    () => (dragState.runId === graph.runId ? dragState.positions : {}),
    [dragState, graph.runId],
  );

  const flow = useMemo(() => toFlow(graph, positions), [graph, positions]);
  const nodes = flow.nodes.map((node) => ({
    ...node,
    selected: node.id === selectedId,
  }));

  const onNodesChange: OnNodesChange = (changes) => {
    setDragState((current) => {
      const base = current.runId === graph.runId ? current.positions : {};
      let touched = false;
      const next = { ...base };
      for (const change of changes) {
        if (change.type === "position" && change.position) {
          next[change.id] = change.position;
          touched = true;
        }
      }
      return touched ? { runId: graph.runId, positions: next } : current;
    });
  };

  function resetLayout() {
    setDragState({ runId: graph.runId, positions: {} });
    setLayoutEpoch((value) => value + 1);
  }

  return (
    <div className="graph-frame">
      <div className="graph-chrome">
        <p className="graph-label">Run graph</p>
        <p className="graph-hint">Drag nodes · Scroll to zoom · Drag canvas to pan</p>
      </div>
      <div className="graph-stage">
        <ReactFlow
          key={`${graph.runId}-${layoutEpoch}`}
          className="axiom-flow"
          nodes={nodes}
          edges={flow.edges}
          nodeTypes={axiomNodeTypes}
          fitView
          fitViewOptions={{ padding: 0.18, maxZoom: 0.96 }}
          onInit={(instance) => {
            const fit = () => instance.fitView({ padding: 0.18, maxZoom: 0.96 });
            fit();
            requestAnimationFrame(fit);
          }}
          minZoom={0.35}
          maxZoom={1.75}
          nodesDraggable
          nodesConnectable={false}
          elementsSelectable
          nodesFocusable
          edgesFocusable={false}
          panOnScroll
          zoomOnScroll
          zoomOnPinch
          panOnDrag
          selectionOnDrag={false}
          proOptions={{ hideAttribution: true }}
          deleteKeyCode={null}
          onNodeClick={(_, node) => onSelect(node.id)}
          onPaneClick={() => onSelect(null)}
          onNodesChange={onNodesChange}
        >
          <Background
            variant={BackgroundVariant.Dots}
            gap={22}
            size={1.2}
            color="var(--graph-dots)"
          />
          <MiniMap
            pannable
            zoomable
            ariaLabel="Graph overview"
            nodeStrokeWidth={2}
            nodeColor={() => "var(--minimap-node)"}
            maskColor="var(--minimap-mask)"
            style={{ width: 140, height: 92 }}
          />
          <Panel position="top-right">
            <GraphTools onReset={resetLayout} />
          </Panel>
        </ReactFlow>
      </div>
    </div>
  );
}

function GraphTools({ onReset }: { onReset: () => void }) {
  const { zoomIn, zoomOut, fitView, setCenter, getNodes } = useReactFlow();
  return (
    <div className="graph-toolbar">
      <Toolbar aria-label="Graph view">
        <ToolbarButton aria-label="Zoom in" onClick={() => zoomIn({ duration: 160 })}>
          <Plus aria-hidden="true" />
        </ToolbarButton>
        <ToolbarButton aria-label="Zoom out" onClick={() => zoomOut({ duration: 160 })}>
          <Minus aria-hidden="true" />
        </ToolbarButton>
        <ToolbarButton
          aria-label="Fit graph"
          onClick={() => fitView({ padding: 0.28, duration: 220, maxZoom: 0.96 })}
        >
          <Maximize2 aria-hidden="true" />
        </ToolbarButton>
        <ToolbarButton
          aria-label="Center selection"
          onClick={() => {
            const selected = getNodes().find((node) => node.selected);
            if (!selected) {
              void fitView({ padding: 0.22, duration: 220, maxZoom: 1.05 });
              return;
            }
            const width = selected.measured?.width ?? 248;
            const height = selected.measured?.height ?? 112;
            setCenter(
              selected.position.x + width / 2,
              selected.position.y + height / 2,
              { zoom: 1.05, duration: 220 },
            );
          }}
        >
          <LocateFixed aria-hidden="true" />
        </ToolbarButton>
        <ToolbarButton aria-label="Reset layout" onClick={onReset}>
          <RotateCcw aria-hidden="true" />
        </ToolbarButton>
      </Toolbar>
    </div>
  );
}
