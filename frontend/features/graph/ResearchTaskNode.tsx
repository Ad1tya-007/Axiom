import type { NodeProps } from "@xyflow/react";
import { BookOpen } from "lucide-react";
import { NodeFrame } from "@/features/graph/NodeFrame";
import type { FlowNode } from "@/features/graph/SupervisorNode";

export function ResearchTaskNode({ data, selected }: NodeProps<FlowNode>) {
  const node =
    data.sourceCount != null ? { ...data, subtitle: `${data.worker} · ${data.sourceCount} sources` } : data;
  return (
    <NodeFrame
      node={node}
      selected={selected}
      kicker={data.taskNumber ? `Task ${String(data.taskNumber).padStart(2, "0")}` : "Task"}
      icon={<BookOpen aria-hidden="true" width={12} height={12} />}
    />
  );
}
