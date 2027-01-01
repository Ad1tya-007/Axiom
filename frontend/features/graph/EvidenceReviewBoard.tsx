"use client";

import { useMemo, useState } from "react";
import { AlertCircle, Check, ShieldAlert, X, type LucideIcon } from "lucide-react";
import {
  deriveOutlineCoverage,
  reviewQueue,
  type OutlineCoverageItem,
} from "@/lib/outline-coverage";
import type { CollectedDossier, CollectedPassage } from "@/lib/types";

const supportCopy: Record<string, { label: string; icon: LucideIcon; tone: string }> = {
  supported: { label: "Accepted", icon: Check, tone: "supported" },
  unsupported: { label: "Rejected", icon: X, tone: "unsupported" },
  snippet_only: { label: "Snippet only", icon: AlertCircle, tone: "snippet_only" },
  supports: { label: "Supports", icon: Check, tone: "supported" },
  contradicts: { label: "Contradicts", icon: X, tone: "unsupported" },
  unclear: { label: "Unclear", icon: AlertCircle, tone: "snippet_only" },
};

export function EvidenceReviewBoard({
  collected,
  outline,
  editable,
  excludedSourceIds,
  excludedEvidenceIds,
  cascadedEvidenceIds,
  onToggleSource,
  onToggleEvidence,
}: {
  collected: CollectedDossier;
  outline: { id: string; label: string }[];
  editable: boolean;
  excludedSourceIds: ReadonlySet<string>;
  excludedEvidenceIds: ReadonlySet<string>;
  cascadedEvidenceIds: ReadonlySet<string>;
  onToggleSource: (sourceId: string) => void;
  onToggleEvidence: (evidenceId: string) => void;
}) {
  const coverage = useMemo(
    () =>
      deriveOutlineCoverage({
        outline,
        collected,
        excludedSourceIds,
        excludedEvidenceIds,
      }),
    [collected, excludedEvidenceIds, excludedSourceIds, outline],
  );
  const queue = useMemo(
    () => reviewQueue(collected, excludedEvidenceIds, excludedSourceIds),
    [collected, excludedEvidenceIds, excludedSourceIds],
  );
  const [selectedOutlineId, setSelectedOutlineId] = useState(outline[0]?.id ?? "");
  const [queueIndex, setQueueIndex] = useState(0);
  const selectedCoverage =
    coverage.find((item) => item.id === selectedOutlineId) ?? coverage[0] ?? null;
  const visiblePassages = passagesForSelection(collected, selectedCoverage);
  const currentQueueItem = queue[Math.min(queueIndex, Math.max(0, queue.length - 1))] ?? null;

  function stepQueue(delta: number) {
    if (queue.length === 0) return;
    setQueueIndex((current) => (current + delta + queue.length) % queue.length);
  }

  return (
    <div className="evidence-board">
      <section className="evidence-board-outline" aria-label="Outline coverage">
        <p className="meta-label">Proposed outline</p>
        {coverage.length === 0 ? (
          <p className="meta">No outline was stored for this gate.</p>
        ) : (
          <ol className="evidence-board-outline-list">
            {coverage.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className={`evidence-board-outline-btn${selectedCoverage?.id === item.id ? " is-selected" : ""}`}
                  onClick={() => setSelectedOutlineId(item.id)}
                >
                  <span>{item.label}</span>
                  <span className={`trace-badge is-${coverageTone(item.state)}`}>{item.state}</span>
                </button>
                <p className="meta">{item.note}</p>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section className="evidence-board-passages" aria-label="Passages for the selected outline item">
        <div className="evidence-board-head">
          <p className="meta-label">
            {selectedCoverage ? selectedCoverage.label : "Collected passages"}
          </p>
          <p className="meta">
            Dropping a passage updates outline coverage immediately. Unlinked items stay unknown.
          </p>
        </div>
        {visiblePassages.length === 0 ? (
          <p className="meta">
            {selectedCoverage?.note ?? "No tightly linked passages are stored for this outline item."}
          </p>
        ) : (
          visiblePassages.map((item) => (
            <PassageCard
              key={item.id}
              item={item}
              editable={editable}
              excluded={
                excludedEvidenceIds.has(item.id) ||
                excludedSourceIds.has(item.sourceId) ||
                cascadedEvidenceIds.has(item.id)
              }
              sourceExcluded={excludedSourceIds.has(item.sourceId) || cascadedEvidenceIds.has(item.id)}
              onToggleEvidence={onToggleEvidence}
              onToggleSource={onToggleSource}
            />
          ))
        )}

        <div className="evidence-board-queue" aria-label="Flagged passage queue">
          <div className="evidence-board-head">
            <p className="meta-label">Review queue</p>
            <p className="meta">
              {queue.length} flagged, snippet-only, or contradicting{" "}
              {queue.length === 1 ? "passage" : "passages"} still included.
            </p>
          </div>
          {currentQueueItem ? (
            <>
              <PassageCard
                item={currentQueueItem}
                editable={editable}
                excluded={false}
                sourceExcluded={false}
                onToggleEvidence={onToggleEvidence}
                onToggleSource={onToggleSource}
              />
              <div className="run-actions">
                <button type="button" className="btn btn-sm" onClick={() => stepQueue(-1)}>
                  Previous
                </button>
                <button type="button" className="btn btn-sm" onClick={() => stepQueue(1)}>
                  Next
                </button>
                {editable ? (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => onToggleEvidence(currentQueueItem.id)}
                  >
                    Exclude and continue
                  </button>
                ) : null}
              </div>
            </>
          ) : (
            <p className="meta">The flagged queue is empty.</p>
          )}
        </div>
      </section>
    </div>
  );
}

function passagesForSelection(
  collected: CollectedDossier,
  coverage: OutlineCoverageItem | null,
): CollectedPassage[] {
  if (!coverage) return collected.evidence;
  const ids = new Set([
    ...coverage.holdingPassageIds,
    ...coverage.remainingPassageIds,
    ...coverage.excludedPassageIds,
  ]);
  if (ids.size === 0) return [];
  return collected.evidence.filter((item) => ids.has(item.id));
}

function coverageTone(state: OutlineCoverageItem["state"]): "ok" | "warning" | "error" | "info" {
  if (state === "supported") return "ok";
  if (state === "uncertain" || state === "unlinked") return "warning";
  return "error";
}

function PassageCard({
  item,
  editable,
  excluded,
  sourceExcluded,
  onToggleEvidence,
  onToggleSource,
}: {
  item: CollectedPassage;
  editable: boolean;
  excluded: boolean;
  sourceExcluded: boolean;
  onToggleEvidence: (evidenceId: string) => void;
  onToggleSource: (sourceId: string) => void;
}) {
  const support = supportCopy[item.semanticSupport || item.supportStatus];
  const Icon = support?.icon ?? AlertCircle;
  return (
    <article className={`dossier-item${excluded ? " dossier-item-excluded" : ""}`}>
      <div className="dossier-item-row">
        {editable ? (
          <input
            type="checkbox"
            className="dossier-select-box"
            checked={!excluded}
            disabled={sourceExcluded}
            aria-label={`Include evidence passage ${item.claim || item.title || item.id}`}
            onChange={() => onToggleEvidence(item.id)}
          />
        ) : null}
        <div className="dossier-item-body">
          <div className="dossier-kicker">
            <span className="badge" data-status={support?.tone ?? "queued"}>
              <Icon aria-hidden="true" />
              {support?.label ?? item.supportStatus}
            </span>
            {item.injectionFlagged ? (
              <span className="dossier-flag-tag">
                <ShieldAlert aria-hidden="true" width={11} height={11} />
                Injection flagged
              </span>
            ) : null}
            <span className="meta">{item.taskId}</span>
            {excluded ? <span className="dossier-excluded-tag">Excluded</span> : null}
          </div>
          <h3>{item.title || "Untitled source"}</h3>
          <p className="meta">{item.domain}</p>
          {item.claim ? <p className="dossier-clamp">Claim · {item.claim}</p> : null}
          <p className="dossier-passage">{item.passage}</p>
          {editable ? (
            <button type="button" className="btn btn-sm" onClick={() => onToggleSource(item.sourceId)}>
              {sourceExcluded ? "Include source" : "Exclude source"}
            </button>
          ) : null}
        </div>
      </div>
    </article>
  );
}
