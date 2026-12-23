"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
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
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { PageHeader } from "@/components/ui/PageHeader";
import { RunTable } from "@/features/research/RunTable";
import { useAuth } from "@/lib/auth";
import {
  RUN_MODEL_FILTERS,
  RUN_STATUS_FILTERS,
  buildRunsPageHref,
  hasActiveRunListFilters,
  parseRunModelFilter,
  parseRunStatusFilter,
  parseRunsPageQuery,
  resolveRunsEmptyKind,
  type RunModelFilter,
  type RunStatusFilter,
  type RunsPageQuery,
} from "@/lib/run-list-query";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const SEARCH_DEBOUNCE_MS = 300;

export function RunsIndex() {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const { isAdmin } = useAuth();
  const {
    runs,
    runsMineOnly,
    runsSummary,
    setRunsMineOnly,
    hasMoreRuns,
    loadingMoreRuns,
    loadMoreRuns,
    searchRuns,
  } = useWorkspace();
  const urlQuery = useMemo(() => parseRunsPageQuery(searchParams), [searchParams]);
  const [draftQuery, setDraftQuery] = useState(urlQuery.q);
  const [seenUrlQuery, setSeenUrlQuery] = useState(urlQuery.q);
  const [switchingScope, setSwitchingScope] = useState(false);
  const [filteredRuns, setFilteredRuns] = useState<Run[]>([]);
  const [filteredCursor, setFilteredCursor] = useState<string | null>(null);
  const [loadedFilterKey, setLoadedFilterKey] = useState("");
  const [filteredLoadingMore, setFilteredLoadingMore] = useState(false);
  const [filteredError, setFilteredError] = useState("");
  const filtersActive = hasActiveRunListFilters(urlQuery);
  const filterKey = `${urlQuery.q}|${urlQuery.status}|${urlQuery.model}|${runsMineOnly ? "mine" : "all"}`;
  const filteredLoading = filtersActive && loadedFilterKey !== filterKey;

  if (urlQuery.q !== seenUrlQuery) {
    setSeenUrlQuery(urlQuery.q);
    setDraftQuery(urlQuery.q);
  }

  useEffect(() => {
    const handle = window.setTimeout(() => {
      const nextQuery = draftQuery.trim();
      if (nextQuery === urlQuery.q) return;
      router.replace(
        buildRunsPageHref(pathname, {
          ...urlQuery,
          q: nextQuery,
        }),
      );
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [draftQuery, pathname, router, urlQuery]);

  function replaceQuery(next: RunsPageQuery) {
    router.replace(buildRunsPageHref(pathname, next));
  }

  function setStatus(next: RunStatusFilter) {
    replaceQuery({ ...urlQuery, q: draftQuery.trim(), status: next });
  }

  function setModel(next: RunModelFilter) {
    replaceQuery({ ...urlQuery, q: draftQuery.trim(), model: next });
  }

  function clearFilters() {
    setDraftQuery("");
    replaceQuery({ q: "", status: "all", model: "all" });
  }

  useEffect(() => {
    if (!filtersActive) return;
    const controller = new AbortController();
    void searchRuns({
      q: urlQuery.q,
      status: urlQuery.status,
      model: urlQuery.model,
      mine: runsMineOnly,
      signal: controller.signal,
    })
      .then((listed) => {
        if (controller.signal.aborted) return;
        setFilteredRuns(listed.runs);
        setFilteredCursor(listed.nextCursor);
        setFilteredError("");
        setLoadedFilterKey(filterKey);
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setFilteredError(error instanceof Error ? error.message : "Could not search runs.");
        setLoadedFilterKey(filterKey);
      });
    return () => controller.abort();
  }, [
    filterKey,
    filtersActive,
    runsMineOnly,
    searchRuns,
    urlQuery.model,
    urlQuery.q,
    urlQuery.status,
    runs,
  ]);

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

  async function handleLoadMore() {
    if (!filtersActive) {
      await loadMoreRuns();
      return;
    }
    if (!filteredCursor || filteredLoadingMore) return;
    setFilteredLoadingMore(true);
    try {
      const listed = await searchRuns({
        q: urlQuery.q,
        status: urlQuery.status,
        model: urlQuery.model,
        mine: runsMineOnly,
        cursor: filteredCursor,
      });
      const existingIds = new Set(filteredRuns.map((item) => item.id));
      setFilteredRuns((current) => [
        ...current,
        ...listed.runs.filter((item) => !existingIds.has(item.id)),
      ]);
      setFilteredCursor(listed.nextCursor);
    } catch (error) {
      setFilteredError(error instanceof Error ? error.message : "Could not load more runs.");
    } finally {
      setFilteredLoadingMore(false);
    }
  }

  const visible = filtersActive ? filteredRuns : runs;
  const showLoadMore = filtersActive ? filteredCursor !== null : hasMoreRuns;
  const loadingMore = filtersActive ? filteredLoadingMore : loadingMoreRuns;
  const emptyKind = resolveRunsEmptyKind({
    loading: filtersActive ? filteredLoading : runsSummary === null && runs.length === 0,
    visibleCount: visible.length,
    hasFilters: filtersActive,
    workspaceRunCount: runs.length,
    totalRuns: runsSummary?.totalRuns ?? null,
  });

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
                value={draftQuery}
                onValueChange={setDraftQuery}
              />
            </div>
          </div>
          <div className="field">
            <span className="meta-label" id="status-filter-label">
              Status
            </span>
            <Select
              value={urlQuery.status}
              onValueChange={(value) => value && setStatus(parseRunStatusFilter(value))}
            >
              <SelectTrigger aria-labelledby="status-filter-label">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {RUN_STATUS_FILTERS.map((filter) => (
                  <SelectItem key={filter.value} value={filter.value}>
                    {filter.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="field">
            <span className="meta-label" id="model-filter-label">
              Model
            </span>
            <Select
              value={urlQuery.model}
              onValueChange={(value) => value && setModel(parseRunModelFilter(value))}
            >
              <SelectTrigger aria-labelledby="model-filter-label">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {RUN_MODEL_FILTERS.map((filter) => (
                  <SelectItem key={filter.value} value={filter.value}>
                    {filter.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        {filteredError ? <p className="body-copy">{filteredError}</p> : null}
        {emptyKind === "loading" ? (
          <LoadingSkeleton label="Loading runs" />
        ) : emptyKind === "workspace" ? (
          <EmptyState
            title="No runs yet"
            body="Start a research run to build your history. Completed reports stay here so you can reopen, rerun, or share them."
            action={
              <Link href="/research" className="btn btn-primary">
                Start research
              </Link>
            }
          />
        ) : emptyKind === "matches" ? (
          <EmptyState
            title="No runs match"
            body="No run in the full history matches that search, status, or model. Try a different filter, or clear the filters to see the list again."
            action={
              <button type="button" className="btn" onClick={clearFilters}>
                Clear filter
              </button>
            }
          />
        ) : (
          <RunTable runs={visible} />
        )}
        {showLoadMore && emptyKind === "none" ? (
          <div className="runs-load-more">
            <button
              type="button"
              className="btn"
              disabled={loadingMore}
              onClick={() => void handleLoadMore()}
            >
              {loadingMore ? "Loading more…" : "Load more"}
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
