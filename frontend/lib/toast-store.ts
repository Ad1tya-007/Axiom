import type { NotificationKind } from "./run-notifications";

export type ToastKind = NotificationKind;

export type ToastAction = {
  label: string;
  href?: string;
  onClick?: () => void;
};

export type ToastInput = {
  id?: string;
  dedupeKey?: string;
  runId?: string;
  runStatus?: string;
  kind?: ToastKind;
  title: string;
  description?: string;
  meta?: string;
  action?: ToastAction;
  /** Auto-dismiss timeout in milliseconds, or null for persistent toasts. */
  durationMs?: number | null;
};

export type ToastItem = {
  id: string;
  dedupeKey?: string;
  runId?: string;
  runStatus?: string;
  kind: ToastKind;
  title: string;
  description?: string;
  meta?: string;
  action?: ToastAction;
  durationMs: number | null;
  createdAt: number;
};

export const MAX_VISIBLE_TOASTS = 4;

export const DEFAULT_TOAST_DURATIONS: Record<ToastKind, number | null> = {
  info: 5000,
  success: 6000,
  warning: 8000,
  error: null,
};

export type ToastStore = {
  push: (input: ToastInput) => string;
  dismiss: (id: string) => void;
  dismissByRun: (runId: string, options?: { onlyStatuses?: readonly string[] }) => void;
  clear: () => void;
  getSnapshot: () => readonly ToastItem[];
  subscribe: (listener: () => void) => () => void;
};

export function createToastStore(maxVisible: number = MAX_VISIBLE_TOASTS): ToastStore {
  const listeners = new Set<() => void>();
  let items: ToastItem[] = [];
  let seq = 0;

  function emit() {
    listeners.forEach((listener) => listener());
  }

  function evictIfNeeded(list: ToastItem[]): ToastItem[] {
    if (list.length <= maxVisible) return list;
    const next = list.slice();
    while (next.length > maxVisible) {
      // Prefer evicting the oldest auto-dismissing toast before evicting a persistent one.
      const autoIndex = next.findIndex((item) => item.durationMs !== null);
      if (autoIndex !== -1) {
        next.splice(autoIndex, 1);
      } else {
        next.shift();
      }
    }
    return next;
  }

  return {
    push(input: ToastInput): string {
      if (input.dedupeKey) {
        const duplicate = items.find((item) => item.dedupeKey === input.dedupeKey);
        if (duplicate) return duplicate.id;
      }

      const kind: ToastKind = input.kind ?? "info";
      const durationMs =
        input.durationMs === undefined ? DEFAULT_TOAST_DURATIONS[kind] : input.durationMs;
      seq += 1;
      const id = input.id ?? `toast-${seq}`;
      const nextItem: ToastItem = {
        id,
        dedupeKey: input.dedupeKey,
        runId: input.runId,
        runStatus: input.runStatus,
        kind,
        title: input.title,
        description: input.description,
        meta: input.meta,
        action: input.action,
        durationMs,
        createdAt: Date.now(),
      };

      // If this toast supersedes an earlier lifecycle toast for the same run, replace it.
      const filtered = input.runId
        ? items.filter((item) => item.runId !== input.runId)
        : items;

      items = evictIfNeeded([...filtered, nextItem]);
      emit();
      return id;
    },

    dismiss(id: string): void {
      const next = items.filter((item) => item.id !== id);
      if (next.length === items.length) return;
      items = next;
      emit();
    },

    dismissByRun(runId: string, options?: { onlyStatuses?: readonly string[] }): void {
      const only = options?.onlyStatuses ? new Set(options.onlyStatuses) : null;
      const next = items.filter((item) => {
        if (item.runId !== runId) return true;
        if (!only) return false;
        return !item.runStatus || !only.has(item.runStatus);
      });
      if (next.length === items.length) return;
      items = next;
      emit();
    },

    clear(): void {
      if (items.length === 0) return;
      items = [];
      emit();
    },

    getSnapshot(): readonly ToastItem[] {
      return items;
    },

    subscribe(listener: () => void): () => void {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

export const toastStore = createToastStore(MAX_VISIBLE_TOASTS);
