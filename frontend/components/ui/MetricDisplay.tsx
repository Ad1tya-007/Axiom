"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import { Info } from "lucide-react";

export function MetricDisplay({
  label,
  value,
  detail,
  hint,
  trend,
}: {
  label: string;
  value: string;
  detail: string;
  hint?: string;
  trend?: string;
}) {
  return (
    <div className="eval-metric">
      <div className="flex items-center gap-1.5">
        <span className="meta-label">{label}</span>
        {hint ? (
          <Tooltip>
            <TooltipTrigger aria-label={`About ${label}`} className="icon-button" style={{ minHeight: 22, width: 22, padding: 0 }}>
              <Info aria-hidden="true" />
            </TooltipTrigger>
            <TooltipContent>{hint}</TooltipContent>
          </Tooltip>
        ) : null}
      </div>
      <div className="value">{value}</div>
      <p className="metric-hint" style={{ textAlign: "left" }}>
        {detail}
      </p>
      {trend ? <p className="meta" style={{ marginTop: 6 }}>{trend}</p> : null}
    </div>
  );
}
