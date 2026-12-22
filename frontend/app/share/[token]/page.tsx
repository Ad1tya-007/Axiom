"use client";

import { useParams } from "next/navigation";
import { SharedReportView } from "@/features/report/SharedReportView";

export default function Page() {
  const params = useParams<{ token: string }>();
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  return <SharedReportView key={token} token={token} />;
}
