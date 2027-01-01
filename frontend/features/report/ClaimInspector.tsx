"use client";

import Link from "next/link";
import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerTitle } from "@ui-sdk/react/drawer";
import { Waypoints, X } from "lucide-react";
import type { ClaimInspection } from "@/lib/claim-inspector";

function tone(value: string | undefined): "ok" | "warning" | "error" | "info" {
  if (value === "supported" || value === "supports" || value === "matched") return "ok";
  if (value === "snippet_only" || value === "unclear" || value === "uncertain") return "warning";
  if (value === "unsupported" || value === "contradicts" || value === "unmatched") return "error";
  return "info";
}

export function ClaimInspector({
  inspection,
  runId,
  open,
  onOpenChange,
  onOpenSource,
  compact = false,
}: {
  inspection: ClaimInspection | null;
  runId?: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onOpenSource: (id: string) => void;
  compact?: boolean;
}) {
  const body = inspection ? (
    <ClaimInspectorBody inspection={inspection} runId={runId} onOpenSource={onOpenSource} />
  ) : (
    <p className="meta">Select a sentence or critic gap to inspect the stored evidence behind it.</p>
  );

  if (compact) {
    return (
      <Drawer open={open} onOpenChange={onOpenChange} side="right">
        <DrawerBackdrop />
        <DrawerContent>
          <div className="drawer-header-row">
            <span className="meta-label">Claim inspector</span>
            <DrawerClose className="icon-button" aria-label="Close claim inspector">
              <X aria-hidden="true" />
            </DrawerClose>
          </div>
          <DrawerTitle className="source-drawer-title">Why this sentence is here</DrawerTitle>
          {body}
        </DrawerContent>
      </Drawer>
    );
  }

  return (
    <div className="panel panel-pad claim-inspector" aria-label="Claim inspector">
      <p className="meta-label">Claim inspector</p>
      {body}
    </div>
  );
}

function ClaimInspectorBody({
  inspection,
  runId,
  onOpenSource,
}: {
  inspection: ClaimInspection;
  runId?: string;
  onOpenSource: (id: string) => void;
}) {
  const taskId = inspection.passages.find((item) => item.confidence === "matched")?.evidence.taskId;
  return (
    <div className="claim-inspector-body">
      <p className={`trace-badge is-${tone(inspection.confidence)}`}>{inspection.confidence}</p>
      <p className="claim-inspector-sentence">{inspection.sentence.text.replace(/\{\{[^{}]+\}\}/g, "").trim()}</p>
      <p className="meta">{inspection.note}</p>

      <section>
        <p className="meta-label">Cited sources</p>
        {inspection.citedSources.length === 0 ? (
          <p className="meta">This sentence has no citation token.</p>
        ) : (
          <ul className="claim-inspector-list">
            {inspection.citedSources.map((source) => (
              <li key={source.id}>
                <button type="button" className="claim-inspector-source" onClick={() => onOpenSource(source.id)}>
                  <strong>{source.title}</strong>
                  <span className="meta">{source.domain}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {inspection.excludedCitedSourceIds.length > 0 ? (
          <p className="meta">
            {inspection.excludedCitedSourceIds.length} cited{" "}
            {inspection.excludedCitedSourceIds.length === 1 ? "source is" : "sources are"} missing or
            marked excluded in the stored approval record.
          </p>
        ) : null}
      </section>

      <section>
        <p className="meta-label">Matching passages</p>
        {inspection.passages.length === 0 ? (
          <p className="meta">No stored passage claim matches this sentence closely enough to show.</p>
        ) : (
          <ul className="claim-inspector-list">
            {inspection.passages.map((item) => (
              <li key={item.evidence.id} className="source-excerpt-card">
                <div className="source-evidence-badges">
                  <span className={`trace-badge is-${tone(item.confidence)}`}>{item.confidence} join</span>
                  <span className={`trace-badge is-${tone(item.evidence.supportStatus)}`}>
                    {item.evidence.supportStatus}
                  </span>
                  {item.evidence.semanticSupport ? (
                    <span className={`trace-badge is-${tone(item.evidence.semanticSupport)}`}>
                      critic: {item.evidence.semanticSupport}
                    </span>
                  ) : null}
                  {item.excluded ? <span className="trace-badge is-warning">excluded at approval</span> : null}
                </div>
                <p className="source-evidence-claim">{item.evidence.claim}</p>
                <p className="body-copy" style={{ margin: 0 }}>
                  {item.evidence.passage}
                </p>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => onOpenSource(item.source.id)}
                >
                  Open {item.source.title}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <p className="meta-label">Critic gaps</p>
        {inspection.criticGaps.length === 0 ? (
          <p className="meta">No critic gap is joined to this sentence.</p>
        ) : (
          <ul className="claim-inspector-list">
            {inspection.criticGaps.map((gap) => (
              <li key={gap.evidenceId}>
                <span className={`trace-badge is-${tone(gap.semanticSupport)}`}>{gap.semanticSupport}</span>
                <span className={`trace-badge is-${tone(gap.confidence)}`}>{gap.confidence} join</span>
                <p className="body-copy" style={{ margin: "6px 0 0" }}>
                  {gap.claim}
                </p>
                {gap.sourceTitle ? <p className="meta">{gap.sourceTitle}</p> : null}
              </li>
            ))}
          </ul>
        )}
      </section>

      {runId && taskId ? (
        <Link className="btn btn-sm" href={`/runs/${runId}?node=${encodeURIComponent(taskId)}`}>
          <Waypoints aria-hidden="true" width={14} height={14} />
          Open producing task
        </Link>
      ) : null}
    </div>
  );
}
