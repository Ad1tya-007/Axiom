import type { NodeTypes } from "@xyflow/react";
import { CriticNode } from "@/features/graph/CriticNode";
import { ResearchTaskNode } from "@/features/graph/ResearchTaskNode";
import { SupervisorNode } from "@/features/graph/SupervisorNode";
import { SynthesisNode } from "@/features/graph/SynthesisNode";

export const axiomNodeTypes: NodeTypes = {
  supervisor: SupervisorNode,
  research: ResearchTaskNode,
  critic: CriticNode,
  synthesis: SynthesisNode,
};
