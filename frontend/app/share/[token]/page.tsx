"use client";

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { PublicShell } from "@/components/shell/PublicShell";
import { SharedReportView } from "@/features/report/SharedReportView";

function SharePageContent() {
  const params = useParams<{ token: string }>();
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  return <SharedReportView key={token} token={token} />;
}

export default function Page() {
  return (
    <Suspense
      fallback={
        <PublicShell>
          <div className="page">
            <LoadingSkeleton label="Loading shared report" />
          </div>
        </PublicShell>
      }
    >
      <SharePageContent />
    </Suspense>
  );
}
