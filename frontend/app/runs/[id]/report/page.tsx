'use client';

import { useParams } from 'next/navigation';
import { ReportLayout } from '@/features/report/ReportLayout';

export default function Page() {
  const params = useParams<{ id: string }>();
  const id = Array.isArray(params.id) ? params.id[0] : params.id;
  return <ReportLayout runId={id} />;
}
