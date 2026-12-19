import { EmptyState } from "@/components/ui/EmptyState";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { InspectorTabs, type InspectorTabValue } from "@/features/graph/InspectorTabs";
import { formatDuration, nodeKindLabel } from "@/lib/formatters";
import type { GraphNode } from "@/lib/types";

export function NodeInspector({
  node,
  initialTab = "overview",
}: {
  node: GraphNode | null;
  initialTab?: InspectorTabValue;
}) {
  if (!node) {
    return (
      <aside className="inspector" aria-label="Inspector">
        <EmptyState title="No task selected" body="Select a node to read its state, payload, and sources. Selection stays in this preview." />
      </aside>
    );
  }

  return (
    <aside className="inspector" aria-label="Inspector">
      <div className="inspector-head">
        <p className="meta-label">{nodeKindLabel[node.kind]}</p>
        <h2 className="section-heading" style={{ marginTop: 4 }}>{node.title}</h2>
        <div style={{ marginTop: 8 }}>
          <StatusBadge status={node.state} />
        </div>
        <dl className="kv" style={{ marginTop: 12 }}>
          <dt>Worker</dt>
          <dd>{node.worker}</dd>
          <dt>Attempt</dt>
          <dd>
            {node.attempt} / {node.maxAttempts}
          </dd>
          <dt>Duration</dt>
          <dd>{node.durationMs != null ? formatDuration(node.durationMs) : "—"}</dd>
        </dl>
      </div>
      <div className="inspector-body">
        <InspectorTabs key={`${node.id}:${initialTab}`} node={node} initialTab={initialTab} />
      </div>
    </aside>
  );
}
