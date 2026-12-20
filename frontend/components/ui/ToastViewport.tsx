"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, type FocusEvent } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Hourglass,
  Info,
  X,
} from "lucide-react";
import {
  extractViewedRunExecutionId,
  extractViewedRunReportId,
} from "@/lib/run-notifications";
import { useToast, type ToastItem } from "@/lib/toast";

function ToastIcon({ item }: { item: ToastItem }) {
  if (item.kind === "success") {
    return <CheckCircle2 aria-hidden="true" />;
  }
  if (item.kind === "error") {
    return <AlertCircle aria-hidden="true" />;
  }
  if (item.kind === "warning") {
    if (
      item.runStatus === "WAITING_PLAN_APPROVAL" ||
      item.runStatus === "WAITING_APPROVAL"
    ) {
      return <Hourglass aria-hidden="true" />;
    }
    return <AlertTriangle aria-hidden="true" />;
  }
  return <Info aria-hidden="true" />;
}

function ToastCard({
  item,
  onDismiss,
}: {
  item: ToastItem;
  onDismiss: (id: string) => void;
}) {
  const hasAutoDismiss = typeof item.durationMs === "number" && item.durationMs > 0;
  const remainingRef = useRef<number>(item.durationMs ?? 0);
  const startedAtRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);
  const hoveredRef = useRef(false);
  const focusedRef = useRef(false);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const scheduleTimer = useCallback(() => {
    if (!hasAutoDismiss) return;
    if (hoveredRef.current || focusedRef.current) return;
    clearTimer();
    const delay = Math.max(0, remainingRef.current);
    startedAtRef.current = Date.now();
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      onDismiss(item.id);
    }, delay);
  }, [clearTimer, hasAutoDismiss, item.id, onDismiss]);

  const pauseTimer = useCallback(() => {
    if (!hasAutoDismiss) return;
    if (timerRef.current !== null && startedAtRef.current !== null) {
      const elapsed = Date.now() - startedAtRef.current;
      remainingRef.current = Math.max(0, remainingRef.current - elapsed);
    }
    startedAtRef.current = null;
    clearTimer();
  }, [clearTimer, hasAutoDismiss]);

  useEffect(() => {
    if (!hasAutoDismiss) return;
    remainingRef.current = item.durationMs ?? 0;
    scheduleTimer();
    return () => {
      clearTimer();
    };
  }, [clearTimer, hasAutoDismiss, item.durationMs, scheduleTimer]);

  function handleMouseEnter() {
    hoveredRef.current = true;
    pauseTimer();
  }

  function handleMouseLeave() {
    hoveredRef.current = false;
    scheduleTimer();
  }

  function handleFocus() {
    focusedRef.current = true;
    pauseTimer();
  }

  function handleBlur(event: FocusEvent<HTMLElement>) {
    if (event.currentTarget.contains(event.relatedTarget as Node | null)) {
      return;
    }
    focusedRef.current = false;
    scheduleTimer();
  }

  const isAlert = item.kind === "error" || item.kind === "warning";

  return (
    <article
      className="toast-card"
      data-kind={item.kind}
      role={isAlert ? "alert" : "status"}
      aria-live={item.kind === "error" ? "assertive" : "polite"}
      aria-atomic="true"
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      onFocus={handleFocus}
      onBlur={handleBlur}
    >
      <div className="toast-icon" aria-hidden="true">
        <ToastIcon item={item} />
      </div>

      <div className="toast-body">
        <div className="toast-head">
          <p className="toast-title">{item.title}</p>
          <button
            type="button"
            className="icon-button toast-dismiss-btn"
            aria-label={`Dismiss ${item.title}`}
            onClick={() => onDismiss(item.id)}
          >
            <X aria-hidden="true" />
          </button>
        </div>

        {item.description ? <p className="toast-description">{item.description}</p> : null}
        {item.meta ? <p className="toast-meta">{item.meta}</p> : null}

        {item.action ? (
          <div className="toast-actions">
            {item.action.href ? (
              <Link
                href={item.action.href}
                className="btn btn-sm toast-action-btn"
                onClick={() => {
                  item.action?.onClick?.();
                  onDismiss(item.id);
                }}
              >
                <span>{item.action.label}</span>
                <ArrowRight aria-hidden="true" />
              </Link>
            ) : (
              <button
                type="button"
                className="btn btn-sm toast-action-btn"
                onClick={() => {
                  item.action?.onClick?.();
                  onDismiss(item.id);
                }}
              >
                <span>{item.action.label}</span>
                <ArrowRight aria-hidden="true" />
              </button>
            )}
          </div>
        ) : null}
      </div>
    </article>
  );
}

export function ToastViewport() {
  const pathname = usePathname();
  const { toasts, dismiss, dismissByRun } = useToast();

  useEffect(() => {
    const executionRunId = extractViewedRunExecutionId(pathname);
    if (executionRunId) {
      dismissByRun(executionRunId);
      return;
    }
    const reportRunId = extractViewedRunReportId(pathname);
    if (reportRunId) {
      dismissByRun(reportRunId, { onlyStatuses: ["COMPLETED"] });
    }
  }, [dismissByRun, pathname]);

  return (
    <section
      className="toast-viewport"
      aria-label="Notifications"
      aria-live="polite"
      aria-relevant="additions text"
    >
      {toasts.map((item) => (
        <ToastCard key={item.id} item={item} onDismiss={dismiss} />
      ))}
    </section>
  );
}
