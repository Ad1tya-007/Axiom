"use client";

import { useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Input } from "@ui-sdk/react/input";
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
import { ChevronDown, Search } from "lucide-react";
import { EmptyState } from "@/components/ui/EmptyState";
import { PageHeader } from "@/components/ui/PageHeader";
import { RunTable } from "@/features/research/RunTable";
import { useAuth } from "@/lib/auth";
import type { RunStatus } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const filters = [
  { value: "all", label: "All statuses" },
  { value: "running", label: "Running" },
  { value: "awaiting_review", label: "Awaiting review" },
  { value: "paused", label: "Paused" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
  { value: "queued", label: "Queued" },
  { value: "cancelled", label: "Cancelled" },
] as const;

type StatusFilter = (typeof filters)[number]["value"];

function parseStatusFilter(raw: string | null): StatusFilter {
  if (raw && filters.some((filter) => filter.value === raw)) {
    return raw as StatusFilter;
  }
  return "all";
}

export function RunsIndex() {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const { isAdmin } = useAuth();
  const { runs, runsMineOnly, setRunsMineOnly, hasMoreRuns, loadingMoreRuns, loadMoreRuns } =
    useWorkspace();
  const [query, setQuery] = useState("");
  const status = parseStatusFilter(searchParams.get("status"));
  const [switchingScope, setSwitchingScope] = useState(false);

  function setStatus(next: StatusFilter) {
    const params = new URLSearchParams(searchParams.toString());
    if (next === "all") {
      params.delete("status");
    } else {
      params.set("status", next);
    }
    const queryString = params.toString();
    router.replace(queryString ? `${pathname}?${queryString}` : pathname);
  }

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return runs.filter((run) => {
      const statusOk = status === "all" || run.status === (status as RunStatus);
      const textOk =
        !needle ||
        run.question.toLowerCase().includes(needle) ||
        run.id.toLowerCase().includes(needle);
      return statusOk && textOk;
    });
  }, [query, runs, status]);

  async function handleScopeChange(value: string) {
    const nextMine = value === "mine";
    if (nextMine === runsMineOnly) return;
    setSwitchingScope(true);
    try {
      await setRunsMineOnly(nextMine);
    } finally {
      setSwitchingScope(false);
    }
  }

  return (
    <div className="page">
      <div className="page-narrow stack-lg">
        <PageHeader
          title="Runs"
          subtitle={
            isAdmin
              ? "Browse workspace research runs, inspect execution graphs, and open synthesized reports."
              : "Browse your research runs, inspect execution graphs, and open synthesized reports."
          }
          actions={
            isAdmin ? (
              <SegmentedControl
                aria-label="Run ownership filter"
                value={runsMineOnly ? "mine" : "all"}
                onValueChange={(value) => {
                  if (value) void handleScopeChange(value);
                }}
              >
                <SegmentedControlIndicator />
                <SegmentedControlItem value="all" disabled={switchingScope}>
                  All runs
                </SegmentedControlItem>
                <SegmentedControlItem value="mine" disabled={switchingScope}>
                  My runs only
                </SegmentedControlItem>
              </SegmentedControl>
            ) : undefined
          }
        />
        <div className="filters">
          <div className="field" style={{ flex: 1, minWidth: 220 }}>
            <label className="meta-label" htmlFor="run-search">
              Search
            </label>
            <div className="search-field-wrap">
              <Search aria-hidden="true" className="search-field-icon" />
              <Input
                id="run-search"
                className="search-input search-input-with-icon"
                placeholder="Filter by question or run id"
                value={query}
                onValueChange={setQuery}
              />
            </div>
          </div>
          <div className="field">
            <span className="meta-label" id="status-filter-label">
              Status
            </span>
            <Select value={status} onValueChange={(value) => value && setStatus(value as StatusFilter)}>
              <SelectTrigger aria-labelledby="status-filter-label">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {filters.map((filter) => (
                  <SelectItem key={filter.value} value={filter.value}>
                    {filter.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        {visible.length === 0 ? (
          <EmptyState
            title="No runs match"
            body="No API run matches that status or phrase. Clear the filter to see the list again."
            action={
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setQuery("");
                  setStatus("all");
                }}
              >
                Clear filter
              </button>
            }
          />
        ) : (
          <RunTable runs={visible} />
        )}
        {hasMoreRuns ? (
          <div className="runs-load-more">
            <button
              type="button"
              className="btn"
              disabled={loadingMoreRuns}
              onClick={() => void loadMoreRuns()}
            >
              {loadingMoreRuns ? "Loading more…" : "Load more"}
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
