import { Suspense } from "react";
import { RunsIndex } from "@/features/runs/RunsIndex";

export default function Page() {
  return (
    <Suspense fallback={<div className="page" />}>
      <RunsIndex />
    </Suspense>
  );
}
