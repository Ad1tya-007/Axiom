import {
  AlertCircle,
  Check,
  Circle,
  Clock,
  Hourglass,
  LoaderCircle,
  Pause,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import { nodeStatusLabel, runStatusLabel } from "@/lib/formatters";
import type { NodeState, RunStatus } from "@/lib/types";

const icons = {
  queued: Clock,
  ready: Circle,
  running: LoaderCircle,
  completed: Check,
  retry: RefreshCw,
  failed: AlertCircle,
  waiting_approval: ShieldAlert,
  paused: Pause,
  awaiting_review: Hourglass,
  cancelled: X,
} as const;

export function StatusBadge({ status }: { status: RunStatus | NodeState }) {
  const Icon = icons[status];
  const label = status in runStatusLabel
    ? runStatusLabel[status as RunStatus]
    : nodeStatusLabel[status as NodeState];
  return (
    <span className="badge" data-status={status}>
      <Icon aria-hidden="true" />
      {label}
    </span>
  );
}
