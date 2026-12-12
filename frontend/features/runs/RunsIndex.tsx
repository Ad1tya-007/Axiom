"use client";

import { useMemo, useState } from "react";
import { Input } from "@ui-sdk/react/input";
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

export function RunsIndex() {
  const { runs } = useWorkspace();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<(typeof filters)[number]["value"]>("all");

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

  return (
    <div className="page">
      <div className="page-narrow stack-lg">
        <PageHeader
          title="Runs"
          subtitle="Browse every research run, inspect execution graphs, and open synthesized reports."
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
            <Select value={status} onValueChange={(value) => value && setStatus(value as typeof status)}>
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
      </div>
    </div>
  );
}
