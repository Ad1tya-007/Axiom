import assert from "node:assert/strict";
import test from "node:test";

import {
  buildRunsPageHref,
  buildRunsPageSearch,
  hasActiveRunListFilters,
  listRunsQueryString,
  parseRunsPageQuery,
  resolveRunsEmptyKind,
} from "../lib/run-list-query.ts";

test("parseRunsPageQuery reads q, status, and model from the URL", () => {
  const params = new URLSearchParams("q=wal+replay&status=failed&model=gpt-4.1");
  assert.deepEqual(parseRunsPageQuery(params), {
    q: "wal replay",
    status: "failed",
    model: "gpt-4.1",
  });
  assert.deepEqual(parseRunsPageQuery(new URLSearchParams("status=archived&model=nope")), {
    q: "",
    status: "all",
    model: "all",
  });
});

test("buildRunsPageSearch omits defaults and keeps active filters shareable", () => {
  assert.equal(buildRunsPageSearch({ q: "", status: "all", model: "all" }), "");
  assert.equal(
    buildRunsPageHref("/runs", { q: " citation ", status: "awaiting_review", model: "gpt-4o" }),
    "/runs?q=citation&status=awaiting_review&model=gpt-4o",
  );
  assert.equal(hasActiveRunListFilters({ q: "", status: "all", model: "all" }), false);
  assert.equal(hasActiveRunListFilters({ q: "wal", status: "all", model: "all" }), true);
});

test("listRunsQueryString sends server search params with pagination and mine", () => {
  assert.equal(listRunsQueryString(), "limit=20");
  assert.equal(
    listRunsQueryString({
      limit: 8,
      mine: true,
      cursor: "abc",
      q: " wal ",
      status: "failed",
      model: "gpt-4.1",
    }),
    "limit=8&mine=true&cursor=abc&q=wal&status=failed&model=gpt-4.1",
  );
  assert.equal(
    listRunsQueryString({ status: "all", model: "all", q: "   " }),
    "limit=20",
  );
});

test("resolveRunsEmptyKind distinguishes an empty workspace from no matches", () => {
  assert.equal(
    resolveRunsEmptyKind({
      loading: true,
      visibleCount: 0,
      hasFilters: false,
      workspaceRunCount: 0,
      totalRuns: 0,
    }),
    "loading",
  );
  assert.equal(
    resolveRunsEmptyKind({
      loading: false,
      visibleCount: 0,
      hasFilters: false,
      workspaceRunCount: 0,
      totalRuns: 0,
    }),
    "workspace",
  );
  assert.equal(
    resolveRunsEmptyKind({
      loading: false,
      visibleCount: 0,
      hasFilters: true,
      workspaceRunCount: 12,
      totalRuns: 40,
    }),
    "matches",
  );
  assert.equal(
    resolveRunsEmptyKind({
      loading: false,
      visibleCount: 3,
      hasFilters: true,
      workspaceRunCount: 12,
      totalRuns: 40,
    }),
    "none",
  );
  assert.equal(
    resolveRunsEmptyKind({
      loading: true,
      visibleCount: 3,
      hasFilters: true,
      workspaceRunCount: 12,
      totalRuns: 40,
    }),
    "loading",
  );
});
