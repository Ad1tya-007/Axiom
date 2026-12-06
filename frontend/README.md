# Axiom frontend

The interface for Axiom, a durable research engine. This package is the visual workspace only: screens, fixtures, and local preview state. It does not call a model, search the web, or persist a run.

**Research that survives failure.**

## Setup

From this directory:

```bash
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Production build:

```bash
npm run build
npm start
```

The app expects Node 22 and React 19. UI behavior comes from `@ui-sdk/react` (`0.1.0-beta`). The execution graph uses `@xyflow/react`.

## Design system

Tokens live in `design-system/tokens.css`. Typography roles live in `design-system/typography.css`. `app/globals.css` maps those variables into the app and styles the UI SDK parts. Do not introduce one-off colors in components.

The palette is a warm graphite canvas, ivory text, and a single acid-lime signal used for selection, the primary action, and a running state. Status is always an icon plus a word, not color alone.

## Screens

- **Research** (`/`) — question composer and recent runs.
- **Runs** (`/runs`) — full sample list, with search and status filters. The Cancelled filter is empty on purpose.
- **Run** (`/runs/[id]`) — graph, inspector, activity, and the approval panel when a run is waiting.
- **Report** (`/runs/[id]/report`) — editorial report for the two completed fixtures. Other runs explain that no report exists.
- **Evaluations** (`/evaluations`) — sample metrics, three charts, and a benchmark table.
- **Settings** (`/settings`) — what demo mode does, and what is not wired up.

`Cmd`/`Ctrl`+`K` opens the command palette.

## Fixture mode

All numbers, reports, and graphs are fixtures in `fixtures/`. The shell shows **Demo mode** because nothing here is a live provider.

`lib/workspace.tsx` is the data seam. Screens ask it for runs, graphs, activity, reports, and evaluations. It merges the fixtures with preview state kept in `sessionStorage`:

- **Start research** records a queued run locally and opens a placeholder graph. It does not execute.
- **Pause, resume, and cancel** change the badge and leave a note. No worker is contacted.
- **Approve synthesis** and **Request revision** store the choice in the browser. Synthesis does not start.
- **Download Markdown** saves the fixture report already on the page.

A missing run id renders an error state. A filter with no rows renders an empty state. The graph shows a skeleton while it loads.

## UI SDK

Before adding a component, read `node_modules/@ui-sdk/react/docs/llms.txt`. The parts are unstyled. Axiom supplies the visuals.

Used for menus, select, segmented controls, tabs, the command palette, tooltips, hover cards, drawers, dialogs, resizable panes, accordion-style disclosure, toolbar focus, and buttons that stay pending while a local preview is recorded.

If a ui-sdk skill is installed for the coding agent, follow that skill and the package docs rather than guessing imports. Each component is imported from its own entry, for example `@ui-sdk/react/tabs`.

## API seam

Components take data as props, or read it through `useWorkspace()`. They do not fetch. A later client can replace the body of `getRun`, `getGraph`, `getReport`, and `getActivity` with API responses of the same types in `lib/types.ts` without redrawing the screens. Until that client exists, controls that would mutate a run stay labeled as previews.
