"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { onSessionCleared, useAuth } from "@/lib/auth";
import {
  toastStore,
  type ToastInput,
  type ToastItem,
  type ToastKind,
} from "@/lib/toast-store";

export type { ToastAction, ToastInput, ToastItem, ToastKind } from "@/lib/toast-store";

type ToastShorthandOptions = Omit<ToastInput, "kind" | "title">;

export type ToastContextValue = {
  toasts: readonly ToastItem[];
  toast: (input: ToastInput) => string;
  success: (title: string, options?: ToastShorthandOptions) => string;
  warning: (title: string, options?: ToastShorthandOptions) => string;
  error: (title: string, options?: ToastShorthandOptions) => string;
  info: (title: string, options?: ToastShorthandOptions) => string;
  dismiss: (id: string) => void;
  dismissByRun: (runId: string, options?: { onlyStatuses?: readonly string[] }) => void;
  clear: () => void;
};

const EMPTY_TOASTS: readonly ToastItem[] = [];

const ToastContext = createContext<ToastContextValue | null>(null);

function getServerSnapshot(): readonly ToastItem[] {
  return EMPTY_TOASTS;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const toasts = useSyncExternalStore(
    toastStore.subscribe,
    toastStore.getSnapshot,
    getServerSnapshot,
  );
  const lastOwnerRef = useRef<string | null>(null);

  useEffect(() => {
    return onSessionCleared(() => {
      lastOwnerRef.current = null;
      toastStore.clear();
    });
  }, []);

  useEffect(() => {
    if (status === "loading") return;
    const nextOwner = status === "authenticated" && user ? user.id : null;
    if (lastOwnerRef.current !== nextOwner) {
      toastStore.clear();
      lastOwnerRef.current = nextOwner;
    }
  }, [status, user]);

  const toast = useCallback((input: ToastInput) => toastStore.push(input), []);

  const createShorthand = useCallback(
    (kind: ToastKind) =>
      (title: string, options?: ToastShorthandOptions) =>
        toastStore.push({ ...options, kind, title }),
    [],
  );

  const success = useMemo(() => createShorthand("success"), [createShorthand]);
  const warning = useMemo(() => createShorthand("warning"), [createShorthand]);
  const error = useMemo(() => createShorthand("error"), [createShorthand]);
  const info = useMemo(() => createShorthand("info"), [createShorthand]);
  const dismiss = useCallback((id: string) => toastStore.dismiss(id), []);
  const dismissByRun = useCallback(
    (runId: string, options?: { onlyStatuses?: readonly string[] }) =>
      toastStore.dismissByRun(runId, options),
    [],
  );
  const clear = useCallback(() => toastStore.clear(), []);

  const value = useMemo<ToastContextValue>(
    () => ({
      toasts,
      toast,
      success,
      warning,
      error,
      info,
      dismiss,
      dismissByRun,
      clear,
    }),
    [clear, dismiss, dismissByRun, error, info, success, toast, toasts, warning],
  );

  return <ToastContext.Provider value={value}>{children}</ToastContext.Provider>;
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside ToastProvider");
  return ctx;
}
