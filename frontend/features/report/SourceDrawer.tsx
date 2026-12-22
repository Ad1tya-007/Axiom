"use client";

import Link from "next/link";
import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerTitle } from "@ui-sdk/react/drawer";
import { ExternalLink, Waypoints, X } from "lucide-react";
import { formatTimestamp } from "@/lib/formatters";
import { formatLatency } from "@/lib/trace-format";
import type { Source } from "@/lib/types";

function supportTone(status: string | undefined): "ok" | "warning" | "error" | "info" {
  if (status === "supported" || status === "supports") return "ok";
  if (status === "snippet_only" || status === "unclear") return "warning";
  if (status === "unsupported" || status === "contradicts") return "error";
  return "info";
}

export function SourceDrawer({
  runId,
  source,
  onOpenChange,
}: {
  runId?: string;
  source: Source | null;
  onOpenChange: (open: boolean) => void;
}) {
  const provenance = source?.provenance;
  const linkedEvidence = provenance?.evidence ?? [];
  const fetchStatus = provenance?.fetchStatus;

  return (
    <Drawer open={source != null} onOpenChange={onOpenChange} side="right">
      <DrawerBackdrop />
      <DrawerContent>
        <div className="drawer-header-row">
          <span className="meta-label">Citation lineage</span>
          <DrawerClose className="icon-button" aria-label="Close source drawer">
            <X aria-hidden="true" />
          </DrawerClose>
        </div>

        <DrawerTitle className="source-drawer-title">
          {source?.title ?? "Source"}
        </DrawerTitle>

        {source ? (
          <div className="source-drawer-body">
            <div className="source-drawer-meta">
              <span className="source-monogram" aria-hidden="true">
                {(source.domain || source.publisher || "?").slice(0, 1).toUpperCase()}
              </span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <p className="source-drawer-domain">
                  {source.publisher} · {source.domain}
                </p>
                <div className="source-drawer-submeta">
                  <span className="meta">Retrieved {formatTimestamp(source.retrievedAt)}</span>
                  {fetchStatus ? (
                    <span
                      className={`trace-badge is-${fetchStatus === "ok" || fetchStatus === "uploaded" ? "ok" : "warning"}`}
                    >
                      fetch: {fetchStatus}
                    </span>
                  ) : null}
                  {source.origin === "seed" ? (
                    <span className="trace-badge is-info">
                      seed{source.seedKind ? `: ${source.seedKind}` : ""}
                    </span>
                  ) : null}
                </div>
              </div>
            </div>

            {linkedEvidence.length > 0 ? (
              <div className="source-lineage-section">
                <p className="meta-label" style={{ marginBottom: 8 }}>
                  Verified evidence ({linkedEvidence.length})
                </p>
                <ul className="source-lineage-list">
                  {linkedEvidence.map((item) => (
                    <li key={item.id} className="source-excerpt-card">
                      <div className="source-evidence-badges">
                        <span className={`trace-badge is-${supportTone(item.supportStatus)}`}>
                          {item.supportStatus}
                        </span>
                        {item.semanticSupport ? (
                          <span className={`trace-badge is-${supportTone(item.semanticSupport)}`}>
                            critic: {item.semanticSupport}
                          </span>
                        ) : null}
                      </div>
                      {item.claim ? (
                        <p className="source-evidence-claim">{item.claim}</p>
                      ) : null}
                      <p className="body-copy" style={{ margin: 0 }}>
                        {item.passage}
                      </p>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="source-excerpt-card">
                <p className="meta-label" style={{ marginBottom: 6 }}>
                  Excerpt
                </p>
                <p className="body-copy" style={{ margin: 0 }}>
                  {source.excerpt}
                </p>
              </div>
            )}

            {provenance?.taskId ? (
              <div className="source-excerpt-card source-origin-card">
                <p className="meta-label" style={{ marginBottom: 8 }}>
                  Execution origin
                </p>
                <dl className="provenance-kv">
                  <dt>Task</dt>
                  <dd>
                    <span>{provenance.taskTitle ?? provenance.taskId}</span>{" "}
                    <code className="trace-hash">{provenance.taskId}</code>
                  </dd>
                  {provenance.searchQuery ? (
                    <>
                      <dt>Query</dt>
                      <dd>{provenance.searchQuery}</dd>
                    </>
                  ) : null}
                  {provenance.toolCalls && provenance.toolCalls.length > 0 ? (
                    <>
                      <dt>Calls</dt>
                      <dd>
                        {provenance.toolCalls
                          .map((tc) => `${tc.toolName} (${formatLatency(tc.latencyMs)})`)
                          .join(" · ")}
                      </dd>
                    </>
                  ) : null}
                </dl>
              </div>
            ) : null}

            <div className="source-drawer-actions">
              {runId && provenance?.taskId ? (
                <Link
                  className="btn btn-primary"
                  href={`/runs/${runId}?node=${encodeURIComponent(provenance.taskId)}`}
                >
                  <Waypoints aria-hidden="true" width={14} height={14} />
                  Inspect in execution graph
                </Link>
              ) : null}
              {/^https?:\/\//i.test(source.url) ? (
                <a
                  className={runId && provenance?.taskId ? "btn" : "btn btn-primary"}
                  href={source.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open source
                  <ExternalLink aria-hidden="true" width={14} height={14} />
                </a>
              ) : (
                <span className="meta">{source.filename || "Uploaded seed document"}</span>
              )}
              <DrawerClose className="btn">Close</DrawerClose>
            </div>
          </div>
        ) : null}
      </DrawerContent>
    </Drawer>
  );
}
