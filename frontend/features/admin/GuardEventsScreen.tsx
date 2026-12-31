"use client";

import { useCallback, useEffect, useState } from "react";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@ui-sdk/react/select";
import {
  ChevronDown,
  Download,
  LoaderCircle,
  RefreshCw,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";
import { PageHeader } from "@/components/ui/PageHeader";
import { downloadGuardEventsExport, getGuardEvents } from "@/lib/api";
import { formatTimestamp } from "@/lib/formatters";
import {
  decisionBadgeStatus,
  decisionLabel,
  formatConfidence,
  formatLatencyMs,
  formatReason,
  layerLabel,
  shortHash,
} from "@/lib/guard-events";
import type {
  GuardEventConfig,
  GuardEventDecision,
  GuardEventItem,
  GuardEventLayer,
  GuardEventSummary,
  GuardEventsQuery,
} from "@/lib/types";

type WindowChoice = "24" | "168" | "720" | "all";

const decisionOptions: { value: "all" | GuardEventDecision; label: string }[] = [
  { value: "all", label: "All decisions" },
  { value: "reject", label: "Rejected" },
  { value: "allow", label: "Allowed" },
  { value: "shadow_reject", label: "Shadow reject" },
  { value: "error_reject", label: "Error (blocked)" },
  { value: "error_allow", label: "Error (allowed)" },
];

const layerOptions: { value: "all" | GuardEventLayer; label: string }[] = [
  { value: "all", label: "All layers" },
  { value: "deterministic", label: "Layer 1 · Deterministic" },
  { value: "llm_gate", label: "Layer 2 · LLM gate" },
  { value: "rate_limit", label: "Rate limit" },
  { value: "secondary_input", label: "Layer 3 · Secondary input" },
  { value: "demo_skip", label: "Demo bypass" },
];

const EMPTY_SUMMARY: GuardEventSummary = {
  totalEvents: 0,
  allowedCount: 0,
  rejectedCount: 0,
  shadowRejectedCount: 0,
  errorCount: 0,
  avgLatencyMs: 0,
  topReasons: [],
  byLayer: [],
};

export function GuardEventsScreen() {
  const [windowChoice, setWindowChoice] = useState<WindowChoice>("168");
  const [decision, setDecision] = useState<"all" | GuardEventDecision>("all");
  const [layer, setLayer] = useState<"all" | GuardEventLayer>("all");
  const [reason, setReason] = useState<string>("");
  const [searchInput, setSearchInput] = useState<string>("");
  const [submittedSearch, setSubmittedSearch] = useState<string>("");

  const [events, setEvents] = useState<GuardEventItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [summary, setSummary] = useState<GuardEventSummary>(EMPTY_SUMMARY);
  const [config, setConfig] = useState<GuardEventConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);

  const buildBaseQuery = useCallback((): Omit<GuardEventsQuery, "cursor"> => {
    return {
      limit: 50,
      ...(decision !== "all" ? { decision } : {}),
      ...(layer !== "all" ? { layer } : {}),
      ...(reason ? { reason } : {}),
      ...(submittedSearch.trim() ? { q: submittedSearch.trim() } : {}),
      ...(windowChoice !== "all" ? { sinceHours: Number(windowChoice) } : {}),
    };
  }, [decision, layer, reason, submittedSearch, windowChoice]);

  useEffect(() => {
    let cancelled = false;
    const query = buildBaseQuery();
    getGuardEvents(query)
      .then((res) => {
        if (cancelled) return;
        setEvents(res.events);
        setNextCursor(res.nextCursor);
        setSummary(res.summary);
        setConfig(res.config);
        setErrorMessage("");
      })
      .catch((err) => {
        if (cancelled) return;
        setErrorMessage(
          err instanceof Error ? err.message : "Could not load guardrail audit events.",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [buildBaseQuery, refreshTick]);

  function handleRefresh() {
    setLoading(true);
    setErrorMessage("");
    setRefreshTick((tick) => tick + 1);
  }

  async function handleLoadMore(cursor: string) {
    setLoadingMore(true);
    setErrorMessage("");
    try {
      const res = await getGuardEvents({
        ...buildBaseQuery(),
        cursor,
      });
      setEvents((prev) => [...prev, ...res.events]);
      setNextCursor(res.nextCursor);
      setSummary(res.summary);
      setConfig(res.config);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not load older guardrail events.",
      );
    } finally {
      setLoadingMore(false);
    }
  }

  async function handleExport() {
    setExporting(true);
    setErrorMessage("");
    try {
      await downloadGuardEventsExport({ ...buildBaseQuery(), limit: 1000 });
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not export guardrail audit events.",
      );
    } finally {
      setExporting(false);
    }
  }

  function handleSearchSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmittedSearch(searchInput.trim());
  }

  function clearFilters() {
    setWindowChoice("168");
    setDecision("all");
    setLayer("all");
    setReason("");
    setSearchInput("");
    setSubmittedSearch("");
  }

  const hasActiveFilters =
    decision !== "all" ||
    layer !== "all" ||
    Boolean(reason) ||
    Boolean(submittedSearch) ||
    windowChoice !== "168";

  const blockedTotal = summary.rejectedCount + summary.shadowRejectedCount;

  return (
    <div className="page">
      <div className="page-wide stack">
      <PageHeader
        title="Guardrails Audit"
        subtitle="Inspect pre-run prompt validation verdicts, injection blocks, and rate-limit events without polluting research runs."
        actions={
          <div className="eval-header-actions">
            <button
              type="button"
              className="btn"
              onClick={handleRefresh}
              disabled={loading}
            >
              <RefreshCw
                aria-hidden="true"
                className={loading ? "spin" : undefined}
                width={14}
                height={14}
              />
              Refresh
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => void handleExport()}
              disabled={exporting}
            >
              <Download aria-hidden="true" width={14} height={14} />
              {exporting ? "Exporting…" : "Export NDJSON"}
            </button>
          </div>
        }
      />

      {config ? (
        <div className="panel panel-pad guard-config-strip" role="region" aria-label="Active guardrail policy">
          <span className="guard-config-pill">
            <ShieldAlert aria-hidden="true" width={13} height={13} />
            Mode: <strong>{config.mode}</strong>
          </span>
          <span className="guard-config-pill">
            Outage policy: <strong>{config.failMode}</strong>
          </span>
          <span className="guard-config-pill">
            Classifier: <strong>{config.model}</strong>
          </span>
          <span className="guard-config-pill">
            Rate limit:{" "}
            <strong>
              {config.rateLimit > 0
                ? `${config.rateLimit} / ${Math.round(config.rateWindowSeconds / 60)}m`
                : "disabled"}
            </strong>
          </span>
          <span className="guard-config-pill">
            Previews:{" "}
            <strong>
              {config.storePreviewEnabled ? "scrubbed (160 chars)" : "redacted (SHA-256 only)"}
            </strong>
          </span>
        </div>
      ) : null}

      <section className="eval-metrics" aria-label="Guardrail summary metrics">
        <div className="eval-metric">
          <span className="label">Total checks</span>
          <div className="value">{summary.totalEvents}</div>
          <p className="meta" style={{ margin: "4px 0 0" }}>
            Avg latency {formatLatencyMs(summary.avgLatencyMs)}
          </p>
        </div>
        <div className="eval-metric">
          <span className="label">Allowed</span>
          <div className="value">{summary.allowedCount}</div>
          <p className="meta" style={{ margin: "4px 0 0" }}>
            {summary.totalEvents > 0
              ? `${Math.round((summary.allowedCount / summary.totalEvents) * 100)}% pass rate`
              : "No checks in window"}
          </p>
        </div>
        <div className="eval-metric">
          <span className="label">Blocked</span>
          <div className="value">{blockedTotal}</div>
          <p className="meta" style={{ margin: "4px 0 0" }}>
            {summary.rejectedCount} enforced
            {summary.shadowRejectedCount > 0
              ? ` · ${summary.shadowRejectedCount} shadow`
              : ""}
          </p>
        </div>
        <div className="eval-metric">
          <span className="label">Guard errors</span>
          <div className="value">{summary.errorCount}</div>
          <p className="meta" style={{ margin: "4px 0 0" }}>
            Classifier timeouts / 5xx
          </p>
        </div>
      </section>

      {summary.topReasons.length > 0 ? (
        <div className="guard-reasons-strip" aria-label="Top verdict reasons">
          <span className="meta">Top reasons:</span>
          {summary.topReasons.map((item) => {
            const active = reason === item.reason;
            return (
              <button
                key={item.reason}
                type="button"
                className={`guard-reason-chip${active ? " is-active" : ""}`}
                onClick={() => setReason(active ? "" : item.reason)}
                aria-pressed={active}
              >
                <span>{formatReason(item.reason)}</span>
                <span className="guard-reason-count">{item.count}</span>
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="panel panel-pad">
        <div className="filters">
          <div>
            <span className="label" style={{ display: "block", marginBottom: 6 }}>
              Time window
            </span>
            <SegmentedControl
              value={windowChoice}
              onValueChange={(val) => setWindowChoice(val as WindowChoice)}
              aria-label="Time window"
            >
              <SegmentedControlIndicator />
              <SegmentedControlItem value="24">24h</SegmentedControlItem>
              <SegmentedControlItem value="168">7d</SegmentedControlItem>
              <SegmentedControlItem value="720">30d</SegmentedControlItem>
              <SegmentedControlItem value="all">All</SegmentedControlItem>
            </SegmentedControl>
          </div>

          <div>
            <span className="label" style={{ display: "block", marginBottom: 6 }}>
              Decision
            </span>
            <Select
              value={decision}
              onValueChange={(val) => setDecision(val as "all" | GuardEventDecision)}
            >
              <SelectTrigger aria-label="Filter by decision" style={{ minWidth: 165 }}>
                <SelectValue>
                  {decisionOptions.find((o) => o.value === decision)?.label ?? "All decisions"}
                </SelectValue>
                <ChevronDown aria-hidden="true" width={14} height={14} />
              </SelectTrigger>
              <SelectContent>
                {decisionOptions.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div>
            <span className="label" style={{ display: "block", marginBottom: 6 }}>
              Layer
            </span>
            <Select
              value={layer}
              onValueChange={(val) => setLayer(val as "all" | GuardEventLayer)}
            >
              <SelectTrigger aria-label="Filter by layer" style={{ minWidth: 185 }}>
                <SelectValue>
                  {layerOptions.find((o) => o.value === layer)?.label ?? "All layers"}
                </SelectValue>
                <ChevronDown aria-hidden="true" width={14} height={14} />
              </SelectTrigger>
              <SelectContent>
                {layerOptions.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <form onSubmit={handleSearchSubmit} className="guard-search-form">
            <label htmlFor="guard-search-input" className="label" style={{ display: "block", marginBottom: 6 }}>
              Search preview, hash, reason, or email
            </label>
            <div className="guard-search-row">
              <div className="guard-search-box">
                <Search aria-hidden="true" width={14} height={14} />
                <input
                  id="guard-search-input"
                  type="search"
                  className="guard-search-input"
                  placeholder="Filter text or SHA-256 prefix…"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                />
              </div>
              <button type="submit" className="btn">
                Apply
              </button>
              {hasActiveFilters ? (
                <button type="button" className="btn" onClick={clearFilters}>
                  <X aria-hidden="true" width={13} height={13} />
                  Clear
                </button>
              ) : null}
            </div>
          </form>
        </div>
      </div>

      {errorMessage ? (
        <div className="panel panel-pad" role="alert" style={{ borderColor: "var(--status-error)" }}>
          <p className="body-copy" style={{ margin: 0, color: "var(--status-error)" }}>
            {errorMessage}
          </p>
        </div>
      ) : null}

      {loading ? (
        <div className="panel panel-pad" style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <LoaderCircle aria-hidden="true" className="spin" width={16} height={16} />
          <span className="meta">Loading guardrail audit events…</span>
        </div>
      ) : events.length === 0 ? (
        <div className="panel panel-pad">
          <p className="body-copy" style={{ margin: 0 }}>
            No guardrail events match the selected filters.
          </p>
        </div>
      ) : (
        <div className="panel table-scroll">
          <table className="data">
            <caption className="sr-only">Prompt guardrail audit events</caption>
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">User</th>
                <th scope="col">Decision</th>
                <th scope="col">Layer / Reason</th>
                <th scope="col">Conf. / Latency</th>
                <th scope="col">Prompt Preview &amp; Hash</th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td className="meta" style={{ whiteSpace: "nowrap" }}>
                    {formatTimestamp(event.createdAt)}
                    <span className="guard-subline">mode: {event.mode}</span>
                  </td>
                  <td>
                    <span style={{ display: "block", fontSize: 13 }}>
                      {event.userEmail ?? "Unknown user"}
                    </span>
                    {event.userName ? (
                      <span className="guard-subline">{event.userName}</span>
                    ) : null}
                  </td>
                  <td>
                    <span
                      className="badge"
                      data-status={decisionBadgeStatus(event.decision)}
                    >
                      {decisionLabel(event.decision)}
                    </span>
                  </td>
                  <td>
                    <span style={{ display: "block", fontSize: 13 }}>
                      {formatReason(event.reason)}
                    </span>
                    <span className="guard-subline">
                      {layerLabel(event.layer)}
                      {event.model ? ` · ${event.model}` : ""}
                    </span>
                  </td>
                  <td className="meta" style={{ whiteSpace: "nowrap" }}>
                    {formatConfidence(event.confidence)} · {formatLatencyMs(event.latencyMs)}
                    {event.promptTokens != null || event.completionTokens != null ? (
                      <span className="guard-subline">
                        {event.promptTokens ?? 0} in / {event.completionTokens ?? 0} out tok
                      </span>
                    ) : null}
                  </td>
                  <td style={{ maxWidth: 380 }}>
                    {event.promptPreview ? (
                      <span className="guard-preview">{event.promptPreview}</span>
                    ) : (
                      <span className="meta" style={{ fontStyle: "italic" }}>
                        Preview redacted
                      </span>
                    )}
                    <span className="guard-subline">
                      <code className="guard-hash" title={event.promptSha256}>
                        sha256:{shortHash(event.promptSha256)}
                      </code>
                      {event.matchedRule ? ` · rule: ${event.matchedRule}` : ""}
                      {event.errorSummary ? ` · ${event.errorSummary}` : ""}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {nextCursor ? (
        <div className="guard-pagination">
          <button
            type="button"
            className="btn"
            onClick={() => void handleLoadMore(nextCursor)}
            disabled={loadingMore}
          >
            {loadingMore ? (
              <>
                <LoaderCircle aria-hidden="true" className="spin" width={14} height={14} />
                Loading more…
              </>
            ) : (
              "Load older events"
            )}
          </button>
        </div>
      ) : null}
      </div>
    </div>
  );
}
