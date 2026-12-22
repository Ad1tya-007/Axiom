import { Suspense } from "react";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { ResearchHome } from "@/features/research/ResearchHome";

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="page">
          <LoadingSkeleton label="Loading research" />
        </div>
      }
    >
      <ResearchHome />
    </Suspense>
  );
}
