import type { ActivityEvent } from "@/lib/types";

export const fixtureActivity: Record<string, ActivityEvent[]> = {
  run_2b80d4: [
    { id: "a1", at: "2026-12-06T10:19:08.000Z", severity: "info", message: "Plan validated", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "a2", at: "2026-12-06T10:19:20.000Z", severity: "info", message: "Research task started", taskId: "task-1", taskLabel: "Passage-grounding suites" },
    { id: "a3", at: "2026-12-06T10:20:02.000Z", severity: "info", message: "Source fetched", taskId: "task-1", taskLabel: "Passage-grounding suites" },
    { id: "a4", at: "2026-12-06T10:21:18.000Z", severity: "success", message: "Evidence accepted", taskId: "task-1", taskLabel: "Passage-grounding suites" },
    { id: "a5", at: "2026-12-06T10:21:30.000Z", severity: "info", message: "Research task started", taskId: "task-2", taskLabel: "2026 open-weight releases" },
    { id: "a6", at: "2026-12-06T10:21:34.000Z", severity: "info", message: "Research task started", taskId: "task-3", taskLabel: "Vendor scorecards" },
    { id: "a7", at: "2026-12-06T10:22:40.000Z", severity: "warning", message: "Fetch timed out", taskId: "task-3", taskLabel: "Vendor scorecards" },
    { id: "a8", at: "2026-12-06T10:22:41.000Z", severity: "warning", message: "Retry scheduled", taskId: "task-3", taskLabel: "Vendor scorecards" },
    { id: "a9", at: "2026-12-06T10:23:05.000Z", severity: "error", message: "Source refused (403)", taskId: "task-4", taskLabel: "Private eval traces" },
    { id: "a10", at: "2026-12-06T10:23:06.000Z", severity: "error", message: "Task failed closed", taskId: "task-4", taskLabel: "Private eval traces" },
    { id: "a11", at: "2026-12-06T10:23:20.000Z", severity: "info", message: "Plan repaired — private-trace task dropped", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "a12", at: "2026-12-06T10:24:00.000Z", severity: "info", message: "Critic is ready and waiting on the release survey", taskId: "critic", taskLabel: "Evidence critic" },
  ],
  run_61af07: [
    { id: "b1", at: "2026-12-06T04:22:10.000Z", severity: "info", message: "Plan validated", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "b2", at: "2026-12-06T04:24:00.000Z", severity: "info", message: "Research task started", taskId: "task-1", taskLabel: "Release notes" },
    { id: "b3", at: "2026-12-06T04:40:12.000Z", severity: "success", message: "Evidence accepted", taskId: "task-1", taskLabel: "Release notes" },
    { id: "b4", at: "2026-12-06T05:02:40.000Z", severity: "warning", message: "Vendor claim flagged — bound not in the notes", taskId: "critic", taskLabel: "Evidence critic" },
    { id: "b5", at: "2026-12-06T05:10:00.000Z", severity: "success", message: "Evidence package assembled", taskId: "critic", taskLabel: "Evidence critic" },
    { id: "b6", at: "2026-12-06T05:34:00.000Z", severity: "warning", message: "Awaiting human approval", taskId: "synthesis", taskLabel: "Synthesis" },
  ],
  run_e31c58: [
    { id: "c1", at: "2026-12-05T16:02:12.000Z", severity: "info", message: "Plan validated", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "c2", at: "2026-12-05T16:04:00.000Z", severity: "success", message: "Evidence accepted", taskId: "task-1", taskLabel: "SQLite write model" },
    { id: "c3", at: "2026-12-05T16:18:00.000Z", severity: "warning", message: "Fetch timed out", taskId: "task-2", taskLabel: "Checkpoint workload notes" },
    { id: "c4", at: "2026-12-05T16:28:00.000Z", severity: "warning", message: "Retry scheduled", taskId: "task-2", taskLabel: "Checkpoint workload notes" },
    { id: "c5", at: "2026-12-05T16:39:00.000Z", severity: "error", message: "Attempts exhausted", taskId: "task-2", taskLabel: "Checkpoint workload notes" },
    { id: "c6", at: "2026-12-05T16:40:00.000Z", severity: "error", message: "Tool budget exhausted — run failed", taskId: "supervisor", taskLabel: "Supervisor" },
  ],
  run_9c4e1a: [
    { id: "d1", at: "2026-12-05T13:41:08.000Z", severity: "info", message: "Plan validated", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "d2", at: "2026-12-05T13:43:20.000Z", severity: "success", message: "Evidence accepted", taskId: "task-1", taskLabel: "Precision-style metrics" },
    { id: "d3", at: "2026-12-05T13:45:40.000Z", severity: "warning", message: "One survey sentence flagged for mixed claim types", taskId: "critic", taskLabel: "Evidence critic" },
    { id: "d4", at: "2026-12-05T13:46:30.000Z", severity: "success", message: "Evidence package approved in the sample", taskId: "synthesis", taskLabel: "Synthesis" },
    { id: "d5", at: "2026-12-05T13:48:00.000Z", severity: "success", message: "Report citation map validated", taskId: "synthesis", taskLabel: "Synthesis" },
  ],
  run_a77d12: [
    { id: "e1", at: "2026-12-04T08:05:10.000Z", severity: "info", message: "Plan validated", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "e2", at: "2026-12-04T08:12:00.000Z", severity: "success", message: "Evidence accepted", taskId: "task-1", taskLabel: "Identifier schemes" },
    { id: "e3", at: "2026-12-04T08:18:00.000Z", severity: "info", message: "Research task ready", taskId: "task-3", taskLabel: "2026 deposit slice" },
    { id: "e4", at: "2026-12-04T08:20:00.000Z", severity: "warning", message: "Run paused — task held", taskId: "task-3", taskLabel: "2026 deposit slice" },
  ],
  run_c0b3e6: [
    { id: "f1", at: "2026-11-28T05:51:10.000Z", severity: "info", message: "Plan validated", taskId: "supervisor", taskLabel: "Supervisor" },
    { id: "f2", at: "2026-11-28T05:58:00.000Z", severity: "success", message: "Evidence accepted", taskId: "task-2", taskLabel: "United Kingdom revisions" },
    { id: "f3", at: "2026-11-28T06:02:00.000Z", severity: "info", message: "No conflicting numerical claim kept", taskId: "critic", taskLabel: "Evidence critic" },
    { id: "f4", at: "2026-11-28T06:05:00.000Z", severity: "success", message: "Report citation map validated", taskId: "synthesis", taskLabel: "Synthesis" },
  ],
};
