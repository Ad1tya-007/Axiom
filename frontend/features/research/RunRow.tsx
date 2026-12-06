"use client";

import { useRouter } from "next/navigation";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@ui-sdk/react/hover-card";
import { DropdownMenu } from "@/components/ui/DropdownMenu";
import { LiveDuration } from "@/components/ui/LiveDuration";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { formatDuration, formatTimestamp } from "@/lib/formatters";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

export function RunRow({ run }: { run: Run }) {
  const router = useRouter();
  const { announce } = useWorkspace();

  return (
    <tr>
      <td style={{ maxWidth: 460 }}>
        <HoverCard>
          <HoverCardTrigger href={`/runs/${run.id}`} className="question-link">
            {run.question}
          </HoverCardTrigger>
          <HoverCardContent>
            <p style={{ margin: 0, fontSize: 13, lineHeight: 1.45 }}>{run.question}</p>
            <p className="meta" style={{ marginTop: 8 }}>
              {run.id}
              {run.preview ? " · local preview" : " · sample run"}
            </p>
          </HoverCardContent>
        </HoverCard>
      </td>
      <td>
        <StatusBadge status={run.status} />
      </td>
      <td className="meta">{run.sourceCount}</td>
      <td className="meta">
        {run.liveElapsedMs != null && run.status === "running" ? (
          <LiveDuration baseMs={run.liveElapsedMs} />
        ) : run.durationMs != null && run.status !== "queued" ? (
          formatDuration(run.durationMs)
        ) : (
          "—"
        )}
      </td>
      <td className="meta">{run.status === "running" ? "Live" : formatTimestamp(run.updatedAt)}</td>
      <td>
        <DropdownMenu
          label={`Actions for ${run.id}`}
          items={[
            { value: "open", label: "Open run" },
            { value: "report", label: run.hasReport ? "Open report" : "Report not ready", disabled: !run.hasReport },
            { value: "copy", label: "Copy run id" },
          ]}
          onAction={(value) => {
            if (value === "open") router.push(`/runs/${run.id}`);
            if (value === "report" && run.hasReport) router.push(`/runs/${run.id}/report`);
            if (value === "copy") {
              void navigator.clipboard.writeText(run.id);
              announce(`Copied ${run.id}`);
            }
          }}
        />
      </td>
    </tr>
  );
}
