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
  DialogContent,
  DialogShortcut,
  DialogTitle,
  DialogTrigger,
} from "@ui-sdk/react/dialog";
import { Search } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/lib/workspace";

export function CommandPalette() {
  const router = useRouter();
  const { runs } = useWorkspace();
  const [open, setOpen] = useState(false);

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
      <DialogContent>
        <DialogTitle className="sr-only">Command palette</DialogTitle>
        <Command
          onAction={(value) => {
            const action = String(value);
            const routes: Record<string, string> = {
              research: "/",
              runs: "/runs",
              evaluations: "/evaluations",
              settings: "/settings",
            };
            if (routes[action]) go(routes[action]);
            else if (action.startsWith("run_")) go(`/runs/${action.split(" ")[0]}`);
          }}
        >
          <div style={{ display: "flex", gap: 8, alignItems: "center", padding: "12px 12px 8px", borderBottom: "1px solid var(--border-subtle)" }}>
            <Search aria-hidden="true" width={14} height={14} />
            <CommandInput aria-label="Search commands" placeholder="Go somewhere or find a sample run" />
          </div>
          <CommandEmpty>No matching commands or sample runs.</CommandEmpty>
          <CommandList>
            <CommandGroup>
              <CommandGroupLabel>Navigate</CommandGroupLabel>
              <CommandItem value="research">Research</CommandItem>
              <CommandItem value="runs">Runs</CommandItem>
              <CommandItem value="evaluations">Evaluations</CommandItem>
              <CommandItem value="settings">Settings</CommandItem>
              <CommandItem value="theme" disabled>
                Graphite palette — theme is fixed
              </CommandItem>
            </CommandGroup>
            <CommandSeparator />
            <CommandGroup>
              <CommandGroupLabel>Sample runs</CommandGroupLabel>
              {runs.slice(0, 8).map((run) => (
                <CommandItem key={run.id} value={`${run.id} ${run.question}`}>
                  <span style={{ minWidth: 0 }}>
                    <span style={{ display: "block" }}>{run.question}</span>
                    <span className="meta">{run.id}</span>
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
