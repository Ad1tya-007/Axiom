import type { Node, NodeProps } from "@xyflow/react";
import { Waypoints } from "lucide-react";
import { NodeFrame } from "@/features/graph/NodeFrame";
import type { GraphNode } from "@/lib/types";

export type FlowNode = Node<GraphNode, "supervisor" | "research" | "critic" | "synthesis">;

export function SupervisorNode({ data, selected }: NodeProps<FlowNode>) {
  return (
    <NodeFrame
      node={data}
      selected={selected}
      kicker="Supervisor"
      icon={<Waypoints aria-hidden="true" width={12} height={12} />}
      handles="source"
    />
  );
}
