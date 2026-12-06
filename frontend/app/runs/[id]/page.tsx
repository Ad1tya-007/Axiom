"use client";

import { useParams } from "next/navigation";
import { RunWorkspace } from "@/features/runs/RunWorkspace";

export default function Page() {
  const params = useParams<{ id: string }>();
  const id = Array.isArray(params.id) ? params.id[0] : params.id;
  return <RunWorkspace runId={id} />;
}
