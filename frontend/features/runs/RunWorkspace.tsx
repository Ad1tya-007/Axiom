"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Resizable, ResizableHandle, ResizablePanel } from "@ui-sdk/react/resizable";
import { Tooltip, TooltipContent, TooltipTrigger } from "@ui-sdk/react/tooltip";
import { Drawer, DrawerBackdrop, DrawerContent, DrawerTitle } from "@ui-sdk/react/drawer";
import { DropdownMenu } from "@/components/ui/DropdownMenu";
import { ErrorState } from "@/components/ui/ErrorState";
import { LiveDuration, LiveStarted } from "@/components/ui/LiveDuration";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ExecutionLogPanel } from "@/features/graph/ExecutionLogPanel";
import { FailedRunPanel } from "@/features/graph/FailedRunPanel";
import { NodeInspector } from "@/features/graph/NodeInspector";
import { downloadCollectedEvidence, downloadRunTrace } from "@/lib/api";
import { LineageExplorer } from "@/features/runs/LineageExplorer";
import { LiveInvestigationView } from "@/features/runs/LiveInvestigationView";
import { RecoveryTimeline } from "@/features/runs/RecoveryTimeline";
import { deriveRecoveryPlayback } from "@/lib/recovery-timeline";
import { RunLineage } from "@/features/runs/RunLineage";
import { RunProgressRail } from "@/features/runs/RunProgressRail";
import { isLiveInvestigation } from "@/lib/live-investigation";
import { formatConfig, formatDuration, formatTimestamp } from "@/lib/formatters";
import { rerunHref } from "@/lib/run-actions";
import type { RunStatus } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";
import { pendingReviewGateInfo, runReviewHref } from "@/lib/workspace-inbox";
import { resolveSelectedNodeId } from "@/lib/workspace-state";

const GraphCanvas = dynamic(
  () => import("@/features/graph/GraphCanvas").then((mod) => mod.GraphCanvas),
  {
    ssr: false,
    loading: () => (
      <div className="graph-frame">
        <LoadingSkeleton label="Loading graph" />
      </div>
    ),
  },
);

function subscribeWide(onChange: () => void) {
  const media = window.matchMedia("(min-width: 1024px)");
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

export function RunWorkspace({
  runId,
  initialNodeId = null,
}: {
  runId: string;
  initialNodeId?: string | null;
}) {
  const router = useRouter();
  const workspace = useWorkspace();
  const run = workspace.getRun(runId);
  const graph = workspace.getGraph(runId);
  const trace = workspace.getTrace(runId);
  const events = workspace.getActivity(runId);
  const [picked, setPicked] = useState<{ runId: string; id: string | null } | null>(null);
  const [inspectOpen, setInspectOpen] = useState(false);
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [pinnedTaskId, setPinnedTaskId] = useState<string | null>(null);
  const [timelineIndex, setTimelineIndex] = useState<number | null>(null);
  const wide = useSyncExternalStore(
    subscribeWide,
    () => window.matchMedia("(min-width: 1024px)").matches,
    () => true,
  );
  const watchRun = workspace.watchRun;
  const selectedId = graph
    ? resolveSelectedNodeId(graph.nodes, picked, runId, initialNodeId)
    : null;

  useEffect(() => watchRun(runId), [runId, watchRun]);

  if (!run || !graph) {
    if (!workspace.isMissing(runId)) {
      return (
        <div className="page">
          <LoadingSkeleton label="Loading run" />
        </div>
      );
    }
    return (
      <div className="page">
        <ErrorState
          title="Run not found"
          body={`The API has no run “${runId}”.`}
          action={
            <Link className="btn" href="/runs">
              Back to runs
            </Link>
          }
        />
      </div>
    );
  }

  const selected = graph.nodes.find((node) => node.id === selectedId) ?? null;
  const canPause = run.status === "running" && run.backendStatus !== "SYNTHESIZING" && run.phase !== "Synthesizing";
  const canResume = run.status === "paused" || run.status === "failed";
  const canCancel = run.status === "running" || run.status === "paused" || run.status === "awaiting_review" || run.status === "queued";
  const collected = run.collected ?? run.approval?.collected;
  const hasCollected = Boolean(
    collected &&
      (collected.findings.length > 0 ||
        collected.sources.length > 0 ||
        collected.evidence.length > 0 ||
        collected.critic !== null),
  );
  const reviewGate = pendingReviewGateInfo(run);
  const allowedDomains = run.config.allowedDomains ?? [];
  const blockedDomains = run.config.blockedDomains ?? [];
  const hasDomainPolicy = allowedDomains.length > 0 || blockedDomains.length > 0;
  const toolCalls = run.metrics?.toolCalls;
  const toolCallCap = run.metrics?.toolCallCap;
  const budgetHigh =
    toolCalls != null && toolCallCap != null && toolCallCap > 0 && toolCalls / toolCallCap >= 0.8;

  function select(id: string | null) {
    setPicked({ runId, id });
    if (!wide && id) setInspectOpen(true);
  }

  function control(status: RunStatus) {
    return workspace.previewControl(run!.id, status);
  }

  async function saveCollected(format: "md" | "json") {
    try {
      await downloadCollectedEvidence(run!.id, format);
      workspace.announce(
        format === "json" ? "Saved collected data (JSON)." : "Saved collected data (Markdown).",
      );
    } catch {
      workspace.announce("Collected data could not be downloaded.");
    }
  }

  async function saveTrace() {
    try {
      await downloadRunTrace(run!.id);
      workspace.announce("Saved execution trace (JSON).");
    } catch {
      workspace.announce("Execution trace could not be downloaded.");
    }
  }

  const deepLinkedToTools =
    Boolean(initialNodeId) &&
    picked?.runId !== runId &&
    selected?.id === initialNodeId &&
    (selected.toolCalls?.length ?? 0) > 0;

  const collapsedControls = [
    !canPause ? { value: "pause", label: "Pause", disabled: true } : null,
    !canResume ? { value: "resume", label: "Resume", disabled: true } : null,
    !canCancel ? { value: "cancel", label: "Cancel", disabled: true } : null,
  ].filter((item): item is { value: string; label: string; disabled: true } => item !== null);

  const playback = deriveRecoveryPlayback({
    run,
    graph,
    trace,
    index: timelineIndex,
  });
  const playbackGraph = playback.graph ?? graph;
  const graphPane = <GraphCanvas graph={playbackGraph} selectedId={selectedId} onSelect={select} />;
  const activity = (
    <ExecutionLogPanel
      events={events}
      trace={trace}
      nodes={graph.nodes}
      selectedNodeId={selectedId}
      onSelectNode={select}
      onDownloadTrace={() => void saveTrace()}
      disconnected={workspace.isDisconnected(runId)}
    />
  );
  const inspector = (
    <NodeInspector node={selected} initialTab={deepLinkedToTools ? "tools" : "overview"} />
  );

  return (
    <div className="run-screen">
      <header className="run-header">
        <div className="run-header-main">
          <div className="run-header-copy">
            <h1>{run.question}</h1>
            <div className="run-meta">
              <StatusBadge status={run.status} />
              <span className="meta run-id">{run.id}</span>
              <span className="meta">{formatConfig(run.config)}</span>
              {toolCalls != null && toolCallCap != null ? (
                <span className={`meta run-budget-pill${budgetHigh ? " is-warning" : ""}`}>
                  Tools {toolCalls}/{toolCallCap}
                </span>
              ) : null}
              {hasDomainPolicy ? (
                <Tooltip>
                  <TooltipTrigger className="meta run-policy-pill">
                    {allowedDomains.length > 0 ? `Allow: ${allowedDomains.length}` : ""}
                    {allowedDomains.length > 0 && blockedDomains.length > 0 ? " · " : ""}
                    {blockedDomains.length > 0 ? `Block: ${blockedDomains.length}` : ""}
                  </TooltipTrigger>
                  <TooltipContent>
                    {[
                      allowedDomains.length ? `Allowed: ${allowedDomains.join(", ")}` : "",
                      blockedDomains.length ? `Blocked: ${blockedDomains.join(", ")}` : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </TooltipContent>
                </Tooltip>
              ) : null}
              {run.liveElapsedMs != null && run.status === "running" ? (
                <>
                  <span className="meta"><LiveStarted baseMs={run.liveElapsedMs} /></span>
                  <span className="meta">Elapsed <LiveDuration baseMs={run.liveElapsedMs} /></span>
                </>
              ) : (
                <>
                  <span className="meta">{run.startedAt ? `Started ${formatTimestamp(run.startedAt)}` : "Not started"}</span>
                  <span className="meta">{run.durationMs != null ? formatDuration(run.durationMs) : "—"}</span>
                </>
              )}
            </div>
            <RunLineage
              runId={run.id}
              hasReport={run.hasReport}
              parentRun={run.parentRun}
              parentRunId={run.parentRunId}
              followUps={run.followUps}
              followUpCount={run.followUpCount}
              followUpContext={run.followUpContext}
            />
            <LineageExplorer
              runId={run.id}
              question={run.question}
              hasReport={run.hasReport}
              parentRun={run.parentRun}
              parentRunId={run.parentRunId}
              followUps={run.followUps}
              followUpContext={run.followUpContext}
            />
          </div>
          <div className="run-actions">
            {canPause ? (
              <ControlButton
                label="Pause"
                hint="Pause the worker."
                onClick={() => void control("paused")}
              />
            ) : null}
            {canResume ? (
              <ControlButton
                label="Resume"
                hint={
                  run.status === "failed"
                    ? "Resume from the failed stage without losing completed work."
                    : "Resume the worker."
                }
                onClick={() => void control("running")}
              />
            ) : null}
            {canCancel ? (
              <ControlButton
                label="Cancel"
                hint="Cancel the run."
                onClick={() => void control("cancelled")}
              />
            ) : null}
            <Link className="btn" href={rerunHref(run.id)}>
              Re-run with changes
            </Link>
            {run.hasReport ? (
              <Link className="btn btn-primary" href={`/runs/${run.id}/report`}>
                Open report
              </Link>
            ) : null}
            <DropdownMenu
              items={[
                ...collapsedControls,
                { value: "copy", label: "Copy run id" },
                { value: "save-trace", label: "Export trace (.json)" },
                {
                  value: "save-md",
                  label: "Save collected data (.md)",
                  disabled: !hasCollected && run.status !== "failed",
                },
                {
                  value: "save-json",
                  label: "Save collected data (.json)",
                  disabled: !hasCollected && run.status !== "failed",
                },
                { value: "report", label: run.hasReport ? "Open report" : "Report not ready", disabled: !run.hasReport },
                { value: "rerun", label: "Re-run with changes" },
                {
                  value: "follow-up",
                  label: run.hasReport ? "Continue / Follow up" : "Follow up after report",
                  disabled: !run.hasReport,
                },
              ]}
              onAction={(value) => {
                if (value === "pause" && canPause) void control("paused");
                if (value === "resume" && canResume) void control("running");
                if (value === "cancel" && canCancel) void control("cancelled");
                if (value === "copy") {
                  void navigator.clipboard.writeText(run.id);
                  workspace.announce(`Copied ${run.id}`);
                }
                if (value === "save-trace") void saveTrace();
                if (value === "save-md") void saveCollected("md");
                if (value === "save-json") void saveCollected("json");
                if (value === "report" && run.hasReport) router.push(`/runs/${run.id}/report`);
                if (value === "rerun") router.push(rerunHref(run.id));
                if (value === "follow-up" && run.hasReport) {
                  router.push(`/runs/${run.id}/report#follow-up-composer`);
                }
              }}
            />
          </div>
        </div>
      </header>

      <RunProgressRail
        run={run}
        graph={graph}
        onResume={() => void control("running")}
      />

      {isLiveInvestigation(run) && !consoleOpen ? (
        <LiveInvestigationView
          run={run}
          graph={graph}
          pinnedTaskId={pinnedTaskId}
          onPinTask={setPinnedTaskId}
          onOpenConsole={() => setConsoleOpen(true)}
        />
      ) : null}

      {isLiveInvestigation(run) && consoleOpen ? (
        <div className="live-console-bar">
          <button type="button" className="btn btn-sm" onClick={() => setConsoleOpen(false)}>
            Back to live investigation
          </button>
        </div>
      ) : null}

      <RecoveryTimeline
        run={run}
        graph={graph}
        trace={trace}
        index={timelineIndex}
        onIndexChange={(next) => {
          setTimelineIndex(next);
          if (next != null) setConsoleOpen(true);
        }}
      />

      {run.status === "failed" ? (
        <div className="run-approval">
          <FailedRunPanel
            errorSummary={run.errorSummary}
            collected={collected}
            onResume={() => control("running")}
            onDownload={saveCollected}
          />
        </div>
      ) : null}
      {run.status === "awaiting_review" ? (
        <div className="run-approval">
          <section className="banner approval-banner review-callout" aria-label="Review required">
            <div className="approval-head">
              <div className="approval-copy">
                <p className="meta-label">{reviewGate.badgeLabel}</p>
                <strong>
                  {reviewGate.gate === "plan"
                    ? "The research plan is ready for a decision"
                    : "Collected evidence is ready for a decision"}
                </strong>
                <p className="plan-approval-sub">
                  Open the review workspace to inspect the {reviewGate.gate === "plan" ? "plan" : "dossier"} and
                  approve or request a revision. The execution graph stays available below.
                </p>
              </div>
              <div className="run-actions">
                <Link className="btn btn-primary" href={runReviewHref(run.id)}>
                  {reviewGate.actionLabel}
                </Link>
              </div>
            </div>
          </section>
        </div>
      ) : null}

      {isLiveInvestigation(run) && !consoleOpen ? null : wide ? (
        <div className="workspace workspace-wide">
          <Resizable style={{ flex: 1, minHeight: 0, width: "100%" }}>
            <ResizablePanel defaultSize={70} minSize={48}>
              <Resizable orientation="vertical" style={{ height: "100%" }}>
                <ResizablePanel defaultSize={58} minSize={40}>
                  {graphPane}
                </ResizablePanel>
                <ResizableHandle aria-label="Resize activity" />
                <ResizablePanel defaultSize={42} minSize={28}>
                  {activity}
                </ResizablePanel>
              </Resizable>
            </ResizablePanel>
            <ResizableHandle aria-label="Resize inspector" />
            <ResizablePanel defaultSize={30} minSize={22} maxSize={42}>
              {inspector}
            </ResizablePanel>
          </Resizable>
        </div>
      ) : (
        <div className="workspace workspace-compact">
          <div className="compact-stack">
            <div className="compact-graph">{graphPane}</div>
            <div className="compact-tools">
              <button type="button" className="btn" onClick={() => setInspectOpen(true)}>
                {selected ? `Inspect ${selected.title}` : "Open inspector"}
              </button>
            </div>
            <div className="compact-activity">{activity}</div>
          </div>
          <Drawer open={inspectOpen} onOpenChange={setInspectOpen} side="right">
            <DrawerBackdrop />
            <DrawerContent>
              <DrawerTitle className="sr-only">Inspector</DrawerTitle>
              {inspector}
            </DrawerContent>
          </Drawer>
        </div>
      )}
    </div>
  );
}

function ControlButton({
  label,
  hint,
  onClick,
}: {
  label: string;
  hint: string;
  onClick: () => void;
}) {
  return (
    <Tooltip>
      <TooltipTrigger className="btn" onClick={onClick}>
        {label}
      </TooltipTrigger>
      <TooltipContent>{hint}</TooltipContent>
    </Tooltip>
  );
}
