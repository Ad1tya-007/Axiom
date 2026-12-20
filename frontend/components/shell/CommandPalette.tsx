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
import { useState } from "react";
import { useAuth } from "@/lib/auth";
import { themePreference } from "@/lib/preferences";
import { useWorkspace } from "@/lib/workspace";

export function CommandPalette() {
  const router = useRouter();
  const { isAdmin, logout } = useAuth();
  const { runs } = useWorkspace();
  const { value: theme } = usePreference(themePreference);
  const [open, setOpen] = useState(false);

  const isDark = theme === "dark";

  function go(href: string) {
    setOpen(false);
    router.push(href);
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger className="palette-trigger" shortcut="mod+k" aria-label="Open command palette">
        <Search aria-hidden="true" />
        <span className="palette-label">Search</span>
        <DialogShortcut />
      </DialogTrigger>
      <DialogBackdrop />
      <DialogContent>
        <DialogTitle className="sr-only">Command palette</DialogTitle>
        <Command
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
            else {
              const targetId = action.split(" ")[0];
              if (runs.some((run) => run.id === targetId)) go(`/runs/${targetId}`);
            }
          }}
        >
          <div className="command-search-row">
            <Search aria-hidden="true" width={15} height={15} />
            <CommandInput aria-label="Search commands" placeholder="Jump to a screen, theme, or research run…" />
          </div>
          <CommandEmpty>No matching commands or runs.</CommandEmpty>
          <CommandList>
            <CommandGroup>
              <CommandGroupLabel>Navigate</CommandGroupLabel>
              <CommandItem value="research">Research</CommandItem>
              <CommandItem value="runs">Runs</CommandItem>
              {isAdmin ? <CommandItem value="evaluations">Evaluations</CommandItem> : null}
              {isAdmin ? <CommandItem value="guardrails">Guardrails Audit</CommandItem> : null}
              {isAdmin ? <CommandItem value="billing">Billing Audit</CommandItem> : null}
              <CommandItem value="settings">Settings</CommandItem>
              <CommandItem value="toggle-theme">
                {isDark ? <Sun aria-hidden="true" width={14} height={14} /> : <Moon aria-hidden="true" width={14} height={14} />}
                <span>{isDark ? "Switch to light mode" : "Switch to dark mode"}</span>
              </CommandItem>
              <CommandItem value="sign-out">
                <LogOut aria-hidden="true" width={14} height={14} />
                <span>Sign out</span>
              </CommandItem>
            </CommandGroup>
            {runs.length > 0 ? (
              <>
                <CommandSeparator />
                <CommandGroup>
                  <CommandGroupLabel>Recent runs</CommandGroupLabel>
                  {runs.slice(0, 8).map((run) => (
                    <CommandItem key={run.id} value={`${run.id} ${run.question}`}>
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
