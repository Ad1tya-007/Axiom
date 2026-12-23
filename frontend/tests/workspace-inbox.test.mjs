import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { formatCostEstimate } from "../lib/formatters.ts";
import {
  formatBadgeCount,
  getPendingReviewRuns,
  isPendingApprovalRun,
  isRunDeletable,
  pendingReviewGateInfo,
  pendingReviewNavHref,
  resolvePendingReviewCount,
  resolveSampleStripStats,
  runReviewHref,
} from "../lib/workspace-inbox.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

function makeRun(overrides) {
  return {
    id: "run-1",
    question: "How does WAL replay work?",
    status: "awaiting_review",
    backendStatus: "WAITING_APPROVAL",
    phase: "Awaiting approval",
    sourceCount: 2,
    startedAt: "2026-12-19T10:00:00Z",
    updatedAt: "2026-12-19T10:02:00Z",
    completedAt: null,
    durationMs: null,
    config: { depth: "survey", sources: "primary", budget: "standard", model: "gpt-4.1-mini" },
    hasReport: false,
    ...overrides,
  };
}

test("pending review helpers identify plan and evidence gates and live badge counts", () => {
  const planRun = makeRun({
    id: "plan-1",
    backendStatus: "WAITING_PLAN_APPROVAL",
    phase: "Awaiting plan approval",
  });
  const evidenceRun = makeRun({ id: "ev-1" });
  const completed = makeRun({
    id: "done-1",
    status: "completed",
    backendStatus: "COMPLETED",
    phase: "Completed",
    hasReport: true,
  });

  assert.equal(isPendingApprovalRun(planRun), true);
  assert.equal(isPendingApprovalRun(evidenceRun), true);
  assert.equal(isPendingApprovalRun(completed), false);
  assert.equal(pendingReviewGateInfo(planRun).actionLabel, "Review plan");
  assert.equal(pendingReviewGateInfo(evidenceRun).actionLabel, "Review evidence");
  assert.equal(runReviewHref("plan-1"), "/runs/plan-1/review");
  assert.equal(pendingReviewNavHref([planRun, evidenceRun]), "/runs/plan-1/review");
  assert.equal(pendingReviewNavHref([]), "/runs?status=awaiting_review");
  assert.equal(isRunDeletable(completed), true);
  assert.equal(
    isRunDeletable(makeRun({ status: "running", backendStatus: "RUNNING", phase: "Research" })),
    false,
  );

  const pending = getPendingReviewRuns([completed, evidenceRun], [planRun]);
  assert.deepEqual(
    pending.map((item) => item.id).sort(),
    ["ev-1", "plan-1"],
  );

  const summary = {
    totalRuns: 4,
    completedRuns: 1,
    activeRuns: 0,
    pendingReviewCount: 2,
    pendingPlanApprovalCount: 1,
    pendingEvidenceApprovalCount: 1,
    medianDurationMs: 40000,
    citationCoverage: { cited: 17, claims: 20, reportCount: 2 },
    pendingReviewRuns: [planRun, evidenceRun],
  };
  assert.equal(resolvePendingReviewCount([completed, evidenceRun, planRun], summary), 2);
  assert.equal(
    resolvePendingReviewCount(
      [
        completed,
        makeRun({
          id: "ev-1",
          status: "completed",
          backendStatus: "COMPLETED",
          phase: "Completed",
        }),
        planRun,
      ],
      summary,
    ),
    1,
  );
  assert.equal(formatBadgeCount(0), null);
  assert.equal(formatBadgeCount(3), "3");
  assert.equal(formatBadgeCount(120), "99+");
});

test("SampleStrip stats use summary citation coverage instead of uncached 0%", () => {
  const runs = [
    makeRun({
      id: "done-1",
      status: "completed",
      backendStatus: "COMPLETED",
      durationMs: 30000,
    }),
  ];
  const stats = resolveSampleStripStats({
    runs,
    reports: [],
    summary: {
      totalRuns: 5,
      completedRuns: 2,
      activeRuns: 1,
      pendingReviewCount: 2,
      pendingPlanApprovalCount: 1,
      pendingEvidenceApprovalCount: 1,
      medianDurationMs: 40000,
      citationCoverage: { cited: 17, claims: 20, reportCount: 2 },
      pendingReviewRuns: [],
    },
  });
  assert.equal(stats.totalRuns, 5);
  assert.equal(stats.cited, 17);
  assert.equal(stats.claims, 20);
  assert.equal(stats.medianDurationMs, 40000);
  assert.equal(stats.hasSummary, true);

  const uncached = resolveSampleStripStats({ runs, reports: [], summary: null });
  assert.equal(uncached.claims, 0);
  assert.equal(uncached.hasSummary, false);
});

test("run cost formatting and SampleStrip source keep non-admin users off /evaluations", () => {
  assert.equal(formatCostEstimate(null, { demoMode: true }), "$0.00");
  assert.equal(formatCostEstimate("0.0145"), "$0.0145");
  assert.equal(formatCostEstimate("1.2"), "$1.20");
  assert.equal(formatCostEstimate("0.01", { running: true }), "—");

  const sampleStrip = fs.readFileSync(
    path.join(frontendRoot, "features/research/SampleStrip.tsx"),
    "utf8",
  );
  assert.match(sampleStrip, /isAdmin \?/);
  assert.match(sampleStrip, /href="\/evaluations"/);
  assert.match(sampleStrip, /href="\/runs\?status=awaiting_review"/);
  assert.match(sampleStrip, /href="\/runs"/);

  const sidebar = fs.readFileSync(path.join(frontendRoot, "components/shell/Sidebar.tsx"), "utf8");
  assert.match(sidebar, /pendingReviewCount/);
  assert.match(sidebar, /nav-badge/);

  const inbox = fs.readFileSync(
    path.join(frontendRoot, "features/research/ApprovalInbox.tsx"),
    "utf8",
  );
  assert.match(inbox, /Needs your review/);
  assert.match(inbox, /runReviewHref/);

  const reviewPage = fs.readFileSync(
    path.join(frontendRoot, "app/runs/[id]/review/page.tsx"),
    "utf8",
  );
  assert.match(reviewPage, /ReviewWorkspace/);

  const reviewWorkspace = fs.readFileSync(
    path.join(frontendRoot, "features/runs/ReviewWorkspace.tsx"),
    "utf8",
  );
  assert.match(reviewWorkspace, /Open execution graph/);
  assert.match(reviewWorkspace, /Approve|PlanApprovalPanel/);
  assert.match(reviewWorkspace, /review-sticky-actions/);

  const runsIndex = fs.readFileSync(path.join(frontendRoot, "features/runs/RunsIndex.tsx"), "utf8");
  assert.match(runsIndex, /Load more/);
  assert.match(runsIndex, /loadMoreRuns/);

  const runRow = fs.readFileSync(path.join(frontendRoot, "features/research/RunRow.tsx"), "utf8");
  assert.match(runRow, /Delete run/);
  assert.match(runRow, /formatCostEstimate/);
  assert.match(runRow, /run\.config\?\.model/);

  const runTable = fs.readFileSync(path.join(frontendRoot, "features/research/RunTable.tsx"), "utf8");
  assert.match(runTable, /Delete this run\?/);
  assert.match(runTable, /DialogBackdrop/);
});
