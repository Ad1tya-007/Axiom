"use client";

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { ReportCompare } from "@/features/report/ReportCompare";

function ComparePageContent() {
  const params = useParams<{ id: string }>();
  const id = Array.isArray(params.id) ? params.id[0] : params.id;
  return <ReportCompare runId={id} />;
}

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="page">
          <LoadingSkeleton label="Loading comparison" />
        </div>
      }
    >
      <ComparePageContent />
    </Suspense>
  );
}
