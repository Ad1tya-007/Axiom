import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import { AlertCircle, Check, ChevronDown, ShieldAlert, X, type LucideIcon } from "lucide-react";
import { StatusBadge } from "@/components/ui/StatusBadge";
import {
  passageMatchesTriageFilter,
  sourceMatchesTriageFilter,
  type EvidenceTriageFilter,
} from "@/lib/approval-selection";
import { formatDate } from "@/lib/formatters";
import type { CollectedDossier, NodeState } from "@/lib/types";

const nodeStates = new Set<NodeState>([
  "queued",
  "ready",
  "running",
  "completed",
  "retry",
  "failed",
  "waiting_approval",
]);

const supportCopy: Record<string, { label: string; icon: LucideIcon; tone: string }> = {
  supported: { label: "Accepted", icon: Check, tone: "supported" },
  unsupported: { label: "Rejected", icon: X, tone: "unsupported" },
  snippet_only: { label: "Snippet only", icon: AlertCircle, tone: "snippet_only" },
  supports: { label: "Supports", icon: Check, tone: "supported" },
  contradicts: { label: "Contradicts", icon: X, tone: "unsupported" },
  unclear: { label: "Unclear", icon: AlertCircle, tone: "snippet_only" },
};

export function CollectedEvidence({
  collected,
  outline,
  defaultOpen = true,
  editable = false,
  excludedSourceIds,
  excludedEvidenceIds,
  cascadedEvidenceIds,
  triageFilter,
  onToggleSource,
  onToggleEvidence,
}: {
  collected: CollectedDossier;
  outline: { id: string; label: string }[];
  defaultOpen?: boolean;
  editable?: boolean;
  excludedSourceIds?: ReadonlySet<string>;
  excludedEvidenceIds?: ReadonlySet<string>;
  cascadedEvidenceIds?: ReadonlySet<string>;
  triageFilter?: EvidenceTriageFilter;
  onToggleSource?: (sourceId: string) => void;
  onToggleEvidence?: (evidenceId: string) => void;
}) {
  const critic = collected.critic;
  const issueCount = critic ? critic.issues.length + critic.gaps.length : 0;
  const passages = new Map(collected.evidence.map((item) => [item.id, item]));
  const excludedSources = excludedSourceIds ?? new Set<string>();
  const excludedEvidence = excludedEvidenceIds ?? new Set<string>();
  const cascadedEvidence = cascadedEvidenceIds ?? new Set<string>();
  const filter = triageFilter ?? {};
  const visibleSources = collected.sources.filter((source) =>
    sourceMatchesTriageFilter(source, collected, filter),
  );
  const visibleEvidence = collected.evidence.filter((item) =>
    passageMatchesTriageFilter(item, filter),
  );
  const includedSourceCount = collected.sources.filter((s) => !excludedSources.has(s.id)).length;
  const includedEvidenceCount = collected.evidence.filter(
    (item) => !excludedEvidence.has(item.id) && !excludedSources.has(item.sourceId),
  ).length;
  const hasSourceExclusions = includedSourceCount < collected.sources.length;
  const hasEvidenceExclusions = includedEvidenceCount < collected.evidence.length;
  const filterActive = Boolean(filter.taskId || filter.domain);

  const counts = `${collected.findings.length} findings · ${
    hasSourceExclusions
      ? `${includedSourceCount}/${collected.sources.length}`
      : collected.sources.length
  } sources · ${
    hasEvidenceExclusions
      ? `${includedEvidenceCount}/${collected.evidence.length}`
      : collected.evidence.length
  } passages`;

  return (
    <Collapsible defaultOpen={defaultOpen} className="approval-collected">
      <CollapsibleTrigger>
        <span>
          Collected evidence
          <span className="meta"> {counts}</span>
        </span>
        <ChevronDown aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <div className="approval-dossier">
        <Tabs defaultValue="findings">
          <TabsList aria-label="Collected evidence">
            <TabsTab value="findings">Findings ({collected.findings.length})</TabsTab>
            <TabsTab value="sources">
              Sources ({hasSourceExclusions ? `${includedSourceCount}/${collected.sources.length}` : collected.sources.length}
              {filterActive ? ` · ${visibleSources.length} shown` : ""})
            </TabsTab>
            <TabsTab value="evidence">
              Evidence ({hasEvidenceExclusions ? `${includedEvidenceCount}/${collected.evidence.length}` : collected.evidence.length}
              {filterActive ? ` · ${visibleEvidence.length} shown` : ""})
            </TabsTab>
            <TabsTab value="critic">Critic{issueCount ? ` (${issueCount})` : ""}</TabsTab>
          </TabsList>
          <TabsPanel value="findings">
            {collected.findings.length === 0 ? (
              <p className="meta">No research findings were stored for this run.</p>
            ) : (
              collected.findings.map((finding) => (
                <article className="dossier-item" key={finding.taskId}>
                  <div className="dossier-kicker">
                    {nodeStates.has(finding.status as NodeState) ? (
                      <StatusBadge status={finding.status as NodeState} />
                    ) : (
                      <span className="meta">{finding.status}</span>
                    )}
                    <span className="meta">{finding.taskId}</span>
                  </div>
                  <h3>{finding.title}</h3>
                  {finding.question ? <p className="dossier-clamp">{finding.question}</p> : null}
                  {finding.summary ? (
                    <p className="body-copy dossier-summary">{finding.summary}</p>
                  ) : (
                    <p className="meta">No summary was stored.</p>
                  )}
                </article>
              ))
            )}
          </TabsPanel>
          <TabsPanel value="sources">
            {collected.sources.length === 0 ? (
              <p className="meta">No sources were stored for this run.</p>
            ) : visibleSources.length === 0 ? (
              <p className="meta">No sources match the current task or domain filter.</p>
            ) : (
              visibleSources.map((source) => {
                const isExcluded = excludedSources.has(source.id);
                return (
                  <article
                    className={`dossier-item${isExcluded ? " dossier-item-excluded" : ""}`}
                    key={source.id}
                  >
                    <div className="dossier-item-row">
                      {editable ? (
                        <input
                          type="checkbox"
                          className="dossier-select-box"
                          checked={!isExcluded}
                          aria-label={`Include source ${source.title || source.url}`}
                          onChange={() => onToggleSource?.(source.id)}
                        />
                      ) : null}
                      <div className="dossier-item-body">
                        <div className="dossier-kicker">
                          <h3>
                            <SourceLink title={source.title} url={source.url} />
                          </h3>
                          {source.injectionFlagged ? (
                            <span className="dossier-flag-tag">
                              <ShieldAlert aria-hidden="true" width={11} height={11} />
                              Injection flagged
                            </span>
                          ) : null}
                          {isExcluded ? <span className="dossier-excluded-tag">Excluded</span> : null}
                        </div>
                        <p className="meta">
                          {[attribution(source.publisher, source.domain), source.retrievedAt ? formatDate(source.retrievedAt) : ""]
                            .filter(Boolean)
                            .join(" · ")}
                          {source.fetchStatus ? ` · ${fetchLabel(source.fetchStatus)}` : ""}
                        </p>
                        <Passage label="Excerpt" text={source.excerpt} />
                      </div>
                    </div>
                  </article>
                );
              })
            )}
          </TabsPanel>
          <TabsPanel value="evidence">
            {collected.evidence.length === 0 ? (
              <p className="meta">No evidence passages were stored for this run.</p>
            ) : visibleEvidence.length === 0 ? (
              <p className="meta">No passages match the current task or domain filter.</p>
            ) : (
              visibleEvidence.map((item) => {
                const sourceExcluded = excludedSources.has(item.sourceId) || cascadedEvidence.has(item.id);
                const isExcluded = sourceExcluded || excludedEvidence.has(item.id);
                return (
                  <article
                    className={`dossier-item${isExcluded ? " dossier-item-excluded" : ""}`}
                    key={item.id}
                  >
                    <div className="dossier-item-row">
                      {editable ? (
                        <input
                          type="checkbox"
                          className="dossier-select-box"
                          checked={!isExcluded}
                          disabled={sourceExcluded}
                          aria-label={`Include evidence passage ${item.claim || item.title || item.id}`}
                          onChange={() => onToggleEvidence?.(item.id)}
                        />
                      ) : null}
                      <div className="dossier-item-body">
                        <div className="dossier-kicker">
                          <SupportMark status={item.supportStatus} />
                          {item.semanticSupport ? <SupportMark status={item.semanticSupport} /> : null}
                          {item.injectionFlagged ? (
                            <span className="dossier-flag-tag">
                              <ShieldAlert aria-hidden="true" width={11} height={11} />
                              Injection flagged
                            </span>
                          ) : null}
                          <span className="meta">{item.taskId}</span>
                          {sourceExcluded ? (
                            <span className="dossier-excluded-tag">Excluded with source</span>
                          ) : isExcluded ? (
                            <span className="dossier-excluded-tag">Excluded</span>
                          ) : null}
                        </div>
                        <h3>
                          <SourceLink title={item.title || "Untitled source"} url={item.url} />
                        </h3>
                        <p className="meta">{attribution(item.publisher, item.domain) || "No publisher stored"}</p>
                        {item.claim ? <p className="dossier-clamp">Claim · {item.claim}</p> : null}
                        <Passage label="Passage" text={item.passage} />
                        {item.excerpt && item.excerpt !== item.passage ? <Passage label="Source excerpt" text={item.excerpt} /> : null}
                      </div>
                    </div>
                  </article>
                );
              })
            )}
          </TabsPanel>
          <TabsPanel value="critic">
            {critic ? (
              <>
                <p className="body-copy dossier-summary">{critic.summary || "The critic stored no summary."}</p>
                <StoredList title="Issues" items={critic.issues} empty="No unresolved issues were stored." />
                <StoredList title="Failed tasks" items={critic.failedTasks} />
                <StoredList title="Ignored revisions" items={critic.revisionsIgnored} />
                <div className="dossier-block">
                  <p className="meta-label">Gaps</p>
                  {critic.gaps.length === 0 ? (
                    <p className="meta">No critic gaps were stored.</p>
                  ) : (
                    <ul className="dossier-list">
                      {critic.gaps.map((gap) => {
                        const passage = passages.get(gap.evidenceId);
                        const label = supportCopy[gap.semanticSupport]?.label ?? gap.semanticSupport;
                        const name = passage ? passage.title || passage.claim : gap.evidenceId;
                        return (
                          <li key={`${gap.evidenceId}-${gap.semanticSupport}`}>
                            {label}: {name}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              </>
            ) : (
              <p className="meta">The critic has not stored a review for this run.</p>
            )}
            {outline.length ? (
              <div className="dossier-block">
                <p className="meta-label">Proposed outline</p>
                <ol className="dossier-list">
                  {outline.map((item) => (
                    <li key={item.id}>{item.label}</li>
                  ))}
                </ol>
              </div>
            ) : null}
          </TabsPanel>
        </Tabs>
        </div>
      </CollapsiblePanel>
    </Collapsible>
  );
}

function SourceLink({ title, url }: { title: string; url: string }) {
  const href = safeHref(url);
  if (!href) return title || "Untitled source";
  return (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {title || href}
    </a>
  );
}

function SupportMark({ status }: { status: string }) {
  const known = supportCopy[status];
  const Icon = known?.icon ?? AlertCircle;
  return (
    <span className="badge" data-status={known?.tone ?? "queued"}>
      <Icon aria-hidden="true" />
      {known?.label ?? status}
    </span>
  );
}

function Passage({ label, text }: { label: string; text: string }) {
  if (!text) return <p className="meta">No {label.toLowerCase()} was stored.</p>;
  if (text.length <= 280) {
    return (
      <p className="dossier-passage">
        <span className="meta-label">{label}</span>
        {text}
      </p>
    );
  }
  return (
    <Collapsible>
      <p className="dossier-clamp">{text}</p>
      <CollapsibleTrigger>
        Full {label.toLowerCase()}
        <ChevronDown aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <p className="dossier-passage">{text}</p>
      </CollapsiblePanel>
    </Collapsible>
  );
}

function StoredList({ title, items, empty }: { title: string; items: string[]; empty?: string }) {
  if (items.length === 0 && !empty) return null;
  return (
    <div className="dossier-block">
      <p className="meta-label">{title}</p>
      {items.length === 0 ? (
        <p className="meta">{empty}</p>
      ) : (
        <ul className="dossier-list">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function attribution(publisher: string, domain: string) {
  if (publisher && domain && publisher !== domain) return `${publisher} · ${domain}`;
  return publisher || domain;
}

function fetchLabel(status: string) {
  if (status === "ok") return "Fetched";
  if (status === "uploaded") return "Uploaded";
  if (status === "blocked") return "Blocked";
  return status;
}

function safeHref(url: string) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") return parsed.href;
  } catch {
    return null;
  }
  return null;
}
