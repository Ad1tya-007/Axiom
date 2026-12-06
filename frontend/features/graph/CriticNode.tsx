import type { NodeProps } from "@xyflow/react";
import { Scale } from "lucide-react";
import { NodeFrame } from "@/features/graph/NodeFrame";
import type { FlowNode } from "@/features/graph/SupervisorNode";

export function CriticNode({ data, selected }: NodeProps<FlowNode>) {
  const node = data.evidence
    ? { ...data, subtitle: `${data.evidence.accepted} accepted · ${data.evidence.flagged} flagged` }
    : data;
  return (
    <NodeFrame
      node={node}
      selected={selected}
      kicker="Evidence critic"
      icon={<Scale aria-hidden="true" width={12} height={12} />}
    />
  );
}
