import { Handle, Position } from "@xyflow/react";
import type { ReactNode } from "react";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { formatDuration } from "@/lib/formatters";
import type { GraphNode } from "@/lib/types";

export function NodeFrame({
  node,
  selected,
  kicker,
  icon,
  handles = "both",
}: {
  node: GraphNode;
  selected?: boolean;
  kicker: string;
  icon: ReactNode;
  handles?: "both" | "source" | "target";
}) {
  return (
    <article
      className="gnode"
      data-kind={node.kind}
      data-state={node.state}
      data-selected={selected ? "true" : "false"}
    >
      {handles !== "source" ? <Handle className="axiom-handle" type="target" position={Position.Left} isConnectable={false} /> : null}
      <div className="gnode-kicker">
        <span className="meta-label" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          {icon}
          {kicker}
        </span>
        {node.state === "running" ? <span className="live-dot" aria-hidden="true" /> : null}
      </div>
      <h3 className="gnode-title">{node.title}</h3>
      <p className="gnode-sub">{node.subtitle}</p>
      <div className="gnode-foot">
        <StatusBadge status={node.state} />
        <span>{node.durationMs != null ? formatDuration(node.durationMs) : "—"}</span>
      </div>
      {handles !== "target" ? <Handle className="axiom-handle" type="source" position={Position.Right} isConnectable={false} /> : null}
    </article>
  );
}
