import type { NodeProps } from "@xyflow/react";
import { PenLine } from "lucide-react";
import { NodeFrame } from "@/features/graph/NodeFrame";
import type { FlowNode } from "@/features/graph/SupervisorNode";

export function SynthesisNode({ data, selected }: NodeProps<FlowNode>) {
  return (
    <NodeFrame
      node={data}
      selected={selected}
      kicker="Synthesis"
      icon={<PenLine aria-hidden="true" width={12} height={12} />}
      handles="target"
    />
  );
}
