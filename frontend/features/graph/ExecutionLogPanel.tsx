"use client";

import { useState } from "react";
import { Download } from "lucide-react";
import { formatTimestamp } from "@/lib/formatters";
import {
  formatAuditDetails,
  formatAuditHeadline,
  formatLatency,
  shortHash,
  toolCallStatusBadges,
} from "@/lib/trace-format";
import type { ActivityEvent, GraphNode, RunTrace } from "@/lib/types";

type LogTab = "activity" | "tools" | "audit";

export function ExecutionLogPanel({
  events,
  trace,
  nodes,
  selectedNodeId,
  onSelectNode,
  onDownloadTrace,
  disconnected = false,
}: {
  events: ActivityEvent[];
  trace?: RunTrace;
  nodes: GraphNode[];
  selectedNodeId: string | null;
  onSelectNode: (taskId: string) => void;
  onDownloadTrace: () => void;
  disconnected?: boolean;
}) {
  const [tab, setTab] = useState<LogTab>("activity");
  const toolCalls = trace?.toolCalls ?? [];
  const approvals = trace?.approvals ?? [];
  const nodeTitles = new Map(nodes.map((node) => [node.id, node.title]));

  return (
    <section className="activity execution-log" aria-label="Execution Log">
      <div className="activity-head execution-log-head">
        <div className="execution-log-title-group">
          <div className="execution-log-heading-row">
            <h2 className="section-heading">Execution Log</h2>
            <span
              className={`activity-live${disconnected ? " is-stale" : ""}`}
              aria-hidden="true"
            />
          </div>
          <div className="execution-log-tabs" role="tablist" aria-label="Execution log views">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "activity"}
              className={`execution-log-tab${tab === "activity" ? " is-active" : ""}`}
              onClick={() => setTab("activity")}
            >
              Activity
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "tools"}
              className={`execution-log-tab${tab === "tools" ? " is-active" : ""}`}
              onClick={() => setTab("tools")}
            >
              Tool Calls ({toolCalls.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "audit"}
              className={`execution-log-tab${tab === "audit" ? " is-active" : ""}`}
              onClick={() => setTab("audit")}
            >
              Audit Log ({approvals.length})
            </button>
          </div>
        </div>
        <button
          type="button"
          className="btn btn-sm execution-log-download"
          onClick={onDownloadTrace}
        >
          <Download aria-hidden="true" width={13} height={13} />
          Download trace (JSON)
        </button>
      </div>

      {tab === "activity" ? (
        events.length === 0 ? (
          <div className="activity-empty">
            <p className="body-copy">
              {disconnected
                ? "Event stream disconnected. Reconnecting."
                : "No messages yet. Tool calls, plan updates, and status changes will land here as the run moves."}
            </p>
          </div>
        ) : (
          <ol className="activity-body">
            {[...events].reverse().map((event, index) => (
              <li
                key={event.id}
                className="activity-row"
                data-latest={index === 0 ? "true" : undefined}
              >
                <time dateTime={event.at}>{formatTimestamp(event.at).replace(" IST", "")}</time>
                <span className="sev" data-severity={event.severity} aria-label={event.severity} />
                <span className="activity-copy">
                  <span className="activity-message">{event.message}</span>
                  {event.taskLabel ? (
                    <span className="activity-task">{event.taskLabel}</span>
                  ) : null}
                </span>
              </li>
            ))}
          </ol>
        )
      ) : null}

      {tab === "tools" ? (
        toolCalls.length === 0 ? (
          <div className="activity-empty">
            <p className="body-copy">
              No tool calls recorded yet. Search queries, fetched URLs, retries, cache hits, and policy blocks will appear here.
            </p>
          </div>
        ) : (
          <ol className="activity-body execution-log-list">
            {toolCalls.map((call) => {
              const badges = toolCallStatusBadges(call);
              const isSelected = selectedNodeId === call.taskId;
              const taskLabel = nodeTitles.get(call.taskId) ?? call.taskId;
              return (
                <li key={call.id} className="execution-tool-item">
                  <button
                    type="button"
                    className={`execution-tool-row${isSelected ? " is-selected" : ""}`}
                    onClick={() => onSelectNode(call.taskId)}
                  >
                    <div className="execution-tool-top">
                      <span className="tool-call-name">{call.toolName}</span>
                      <span className="activity-task">{taskLabel}</span>
                      <span className="execution-tool-badges">
                        {badges.map((badge) => (
                          <span key={badge.label} className={`trace-badge is-${badge.tone}`}>
                            {badge.label}
                          </span>
                        ))}
                        <span className="meta tool-call-latency">
                          {formatLatency(call.latencyMs)}
                        </span>
                      </span>
                    </div>
                    {call.target ? (
                      <span className="execution-tool-target">{call.target}</span>
                    ) : null}
                    {call.errorMessage ? (
                      <span className="execution-tool-error">{call.errorMessage}</span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ol>
        )
      ) : null}

      {tab === "audit" ? (
        approvals.length === 0 ? (
          <div className="activity-empty">
            <p className="body-copy">
              No approval decisions recorded yet. Plan approvals, task edits, domain guardrails, revisions, and evidence approvals will be logged here chronologically.
            </p>
          </div>
        ) : (
          <ol className="activity-body execution-log-list">
            {approvals.map((entry) => {
              const details = formatAuditDetails(entry);
              const hash = entry.effectiveSnapshotHash ?? entry.snapshotHash;
              const hashChanged =
                Boolean(entry.preDecisionSnapshotHash) &&
                Boolean(entry.effectiveSnapshotHash) &&
                entry.preDecisionSnapshotHash !== entry.effectiveSnapshotHash;
              return (
                <li key={entry.id} className="audit-entry-card">
                  <div className="audit-entry-head">
                    <span className="audit-entry-title">{formatAuditHeadline(entry)}</span>
                    <span
                      className={`trace-badge is-${
                        entry.status === "approved"
                          ? "ok"
                          : entry.status === "revised"
                            ? "warning"
                            : "info"
                      }`}
                    >
                      {entry.gate} · {entry.status}
                    </span>
                    <time className="meta" dateTime={entry.resolvedAt ?? entry.createdAt}>
                      {formatTimestamp(entry.resolvedAt ?? entry.createdAt).replace(" IST", "")}
                    </time>
                  </div>

                  {hash ? (
                    <div className="audit-entry-hashes">
                      <span className="meta">Snapshot</span>
                      {hashChanged && entry.preDecisionSnapshotHash ? (
                        <code className="trace-hash" title={entry.preDecisionSnapshotHash}>
                          {shortHash(entry.preDecisionSnapshotHash)}
                        </code>
                      ) : null}
                      {hashChanged ? <span className="meta">→</span> : null}
                      <code className="trace-hash" title={hash}>
                        {shortHash(hash)}
                      </code>
                    </div>
                  ) : null}

                  {details.length > 0 ? (
                    <ul className="audit-entry-details">
                      {details.map((line, index) => (
                        <li key={`${entry.id}-${index}`}>{line}</li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ol>
        )
      ) : null}
    </section>
  );
}
