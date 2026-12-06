"use client";

import { useEffect, useState } from "react";
import { formatDuration, formatTimestamp } from "@/lib/formatters";

export function LiveDuration({ baseMs }: { baseMs: number }) {
  const [extra, setExtra] = useState(0);

  useEffect(() => {
    const origin = Date.now();
    const timer = window.setInterval(() => setExtra(Date.now() - origin), 1000);
    return () => window.clearInterval(timer);
  }, []);

  return <span className="meta">{formatDuration(baseMs + extra)}</span>;
}

export function LiveStarted({ baseMs }: { baseMs: number }) {
  const [label, setLabel] = useState<string | null>(null);

  useEffect(() => {
    const started = Date.now() - baseMs;
    const tick = () => setLabel(formatTimestamp(new Date(started).toISOString()));
    tick();
  }, [baseMs]);

  return <span>{label ? `Started ${label}` : "Started —"}</span>;
}
