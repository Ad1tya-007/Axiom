"use client";

import { Suspense } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { RunWorkspace } from "@/features/runs/RunWorkspace";

function RunPageContent() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const id = Array.isArray(params.id) ? params.id[0] : params.id;
  const requestedNode = searchParams.get("node");
  return <RunWorkspace runId={id} initialNodeId={requestedNode} />;
}

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="page">
          <LoadingSkeleton label="Loading run" />
        </div>
      }
    >
      <RunPageContent />
    </Suspense>
  );
}
