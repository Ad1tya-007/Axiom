"use client";

import { useRouter } from "next/navigation";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandGroupLabel,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandStatus,
} from "@ui-sdk/react/command";
import {
  Dialog,
  DialogBackdrop,
  DialogContent,
  DialogShortcut,
  DialogTitle,
  DialogTrigger,
} from "@ui-sdk/react/dialog";
import { usePreference } from "@ui-sdk/react/preferences";
import { LogOut, Moon, Search, Sun } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useAuth } from "@/lib/auth";
import { themePreference } from "@/lib/preferences";
import type { Run } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const RUN_SEARCH_LIMIT = 8;
const RUN_SEARCH_DEBOUNCE_MS = 250;
const RUN_ID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type PaletteCommand = {
  value: string;
  label: string;
};

export function CommandPalette() {
  const router = useRouter();
  const { isAdmin, logout } = useAuth();
  const { runsMineOnly, searchRuns } = useWorkspace();
  const { value: theme } = usePreference(themePreference);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [paletteRuns, setPaletteRuns] = useState<Run[]>([]);
  const [runSearchStatus, setRunSearchStatus] = useState<"idle" | "loading" | "error">("idle");

  const isDark = theme === "dark";

  const navigateCommands = useMemo<PaletteCommand[]>(
    () => [
      { value: "research", label: "Research" },
      { value: "runs", label: "Runs" },
      ...(isAdmin
        ? [
            { value: "evaluations", label: "Evaluations" },
            { value: "guardrails", label: "Guardrails Audit" },
            { value: "billing", label: "Billing Audit" },
          ]
        : []),
      { value: "settings", label: "Settings" },
      { value: "toggle-theme", label: isDark ? "Switch to light mode" : "Switch to dark mode" },
      { value: "sign-out", label: "Sign out" },
    ],
    [isAdmin, isDark],
  );

  const visibleNavigate = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return navigateCommands;
    return navigateCommands.filter(
      (item) =>
        item.label.toLowerCase().includes(needle) || item.value.toLowerCase().includes(needle),
    );
  }, [navigateCommands, query]);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const handle = window.setTimeout(() => {
      setRunSearchStatus("loading");
      void searchRuns({
        q: query.trim() || undefined,
        limit: RUN_SEARCH_LIMIT,
        mine: runsMineOnly,
        signal: controller.signal,
      })
        .then((listed) => {
          if (controller.signal.aborted) return;
          setPaletteRuns(listed.runs);
          setRunSearchStatus("idle");
        })
        .catch(() => {
          if (controller.signal.aborted) return;
          setPaletteRuns([]);
          setRunSearchStatus("error");
        });
    }, query.trim() ? RUN_SEARCH_DEBOUNCE_MS : 0);
    return () => {
      controller.abort();
      window.clearTimeout(handle);
    };
  }, [open, query, runsMineOnly, searchRuns]);

  function go(href: string) {
    setOpen(false);
    router.push(href);
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setQuery("");
          setPaletteRuns([]);
          setRunSearchStatus("idle");
        }
      }}
    >
      <DialogTrigger className="palette-trigger" shortcut="mod+k" aria-label="Open command palette">
        <Search aria-hidden="true" />
        <span className="palette-label">Search</span>
        <DialogShortcut />
      </DialogTrigger>
      <DialogBackdrop />
      <DialogContent>
        <DialogTitle className="sr-only">Command palette</DialogTitle>
        <Command
          filter={false}
          status={runSearchStatus === "loading" ? "loading" : undefined}
          onQueryChange={(next) => setQuery(next)}
          onAction={(value) => {
            const action = String(value);
            const routes: Record<string, string> = {
              research: "/research",
              runs: "/runs",
              ...(isAdmin
                ? {
                    evaluations: "/evaluations",
                    guardrails: "/admin/guardrails",
                    billing: "/admin/billing",
                  }
                : {}),
              settings: "/settings",
            };
            if (action === "toggle-theme") {
              themePreference.set(isDark ? "light" : "dark");
              setOpen(false);
              return;
            }
            if (action === "sign-out") {
              setOpen(false);
              void logout();
              return;
            }
            if (routes[action]) go(routes[action]);
            else if (RUN_ID_RE.test(action) || paletteRuns.some((run) => run.id === action)) {
              go(`/runs/${action}`);
            }
          }}
        >
          <div className="command-search-row">
            <Search aria-hidden="true" width={15} height={15} />
            <CommandInput aria-label="Search commands" placeholder="Jump to a screen, theme, or research run…" />
          </div>
          {runSearchStatus === "loading" || runSearchStatus === "error" ? (
            <CommandStatus>
              {runSearchStatus === "error" ? "Couldn't search runs." : "Searching runs…"}
            </CommandStatus>
          ) : null}
          <CommandEmpty>No matching commands or runs.</CommandEmpty>
          <CommandList>
            {visibleNavigate.length > 0 ? (
              <CommandGroup>
                <CommandGroupLabel>Navigate</CommandGroupLabel>
                {visibleNavigate.map((item) => (
                  <CommandItem key={item.value} value={item.value} label={item.label}>
                    {item.value === "toggle-theme" ? (
                      <>
                        {isDark ? (
                          <Sun aria-hidden="true" width={14} height={14} />
                        ) : (
                          <Moon aria-hidden="true" width={14} height={14} />
                        )}
                        <span>{item.label}</span>
                      </>
                    ) : item.value === "sign-out" ? (
                      <>
                        <LogOut aria-hidden="true" width={14} height={14} />
                        <span>{item.label}</span>
                      </>
                    ) : (
                      item.label
                    )}
                  </CommandItem>
                ))}
              </CommandGroup>
            ) : null}
            {paletteRuns.length > 0 ? (
              <>
                {visibleNavigate.length > 0 ? <CommandSeparator /> : null}
                <CommandGroup>
                  <CommandGroupLabel>{query.trim() ? "Matching runs" : "Recent runs"}</CommandGroupLabel>
                  {paletteRuns.map((run) => (
                    <CommandItem key={run.id} value={run.id} label={`${run.question} ${run.id}`}>
                      <span style={{ minWidth: 0 }}>
                        <span style={{ display: "block" }}>{run.question}</span>
                        <span className="meta">{run.id}</span>
                      </span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              </>
            ) : null}
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
