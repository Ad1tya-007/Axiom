'use client';

import { Suspense } from 'react';
import { useParams } from 'next/navigation';
import { LoadingSkeleton } from '@/components/ui/LoadingSkeleton';
import { ReportLayout } from '@/features/report/ReportLayout';

function ReportPageContent() {
  const params = useParams<{ id: string }>();
  const id = Array.isArray(params.id) ? params.id[0] : params.id;
  return <ReportLayout runId={id} />;
}

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="page">
          <LoadingSkeleton label="Loading report" />
        </div>
      }
    >
      <ReportPageContent />
    </Suspense>
  );
}
