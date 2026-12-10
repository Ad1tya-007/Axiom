"use client";

import { SegmentedControl, SegmentedControlIndicator, SegmentedControlItem } from "@ui-sdk/react/segmented-control";
import { PageHeader } from "@/components/ui/PageHeader";
import { modelOptions } from "@/lib/formatters";
import { useWorkspace } from "@/lib/workspace";

const shortcuts = [
  ["Command or Ctrl K", "Open the command palette"],
  ["Arrow keys", "Move in menus, tabs, and the depth control"],
  ["Enter", "Choose a menu item or resize-handle collapse where a panel allows it"],
  ["Escape", "Close the palette, a menu, or a drawer"],
];

export function SettingsScreen() {
  const { health } = useWorkspace();
  const demo = health?.demoMode !== false;
  const provider = health?.provider ?? "demo";

  return (
    <div className="page">
      <div className="settings-grid">
        <PageHeader
          title="Settings"
          subtitle="Runs are stored by the API. There is no account."
        />
        <section className="panel panel-pad">
          <p className="meta-label">Mode</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>
            {demo ? "Demo mode is on" : "Demo mode is off"}
          </h2>
          <p className="body-copy">
            {demo
              ? "Model and search calls are simulated. The sidebar chip stays visible while /health reports demoMode."
              : "Live providers are selected. The demo chip is hidden."}{" "}
            The provider reported by /health is {provider}. Runs you start from Research are sent to the API.
          </p>
        </section>
        <section className="panel panel-pad">
          <p className="meta-label">Models</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>Per-run OpenAI model selection</h2>
          <p className="body-copy">
            Choose a model in the Research composer before starting a run. Stronger models produce better research plans and more thorough cited reports, at higher token cost and slower speed. Unspecified runs fall back to the server default (gpt-4o-mini). Demo mode simulates all model calls.
          </p>
          <dl className="kv" style={{ marginTop: 12, gridTemplateColumns: "180px 1fr" }}>
            {modelOptions.flatMap((option) => [
              <dt key={`${option.value}-k`}>{option.value}</dt>,
              <dd key={`${option.value}-v`}>{option.note}</dd>,
            ])}
          </dl>
        </section>
        <section className="panel panel-pad">
          <p className="meta-label">Appearance</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>Graphite instrument palette</h2>
          <p className="body-copy">The workspace is dark by design. A light theme is not part of this pass.</p>
          <div style={{ marginTop: 12 }}>
            <SegmentedControl aria-label="Theme" value="graphite" disabled>
              <SegmentedControlIndicator />
              <SegmentedControlItem value="light">Light</SegmentedControlItem>
              <SegmentedControlItem value="graphite">Graphite</SegmentedControlItem>
            </SegmentedControl>
            <p className="meta" style={{ marginTop: 8 }}>The instrument palette is fixed in this build.</p>
          </div>
        </section>
        <section className="panel panel-pad">
          <p className="meta-label">Keyboard</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>Shortcuts</h2>
          <dl className="kv" style={{ marginTop: 12, gridTemplateColumns: "160px 1fr" }}>
            {shortcuts.flatMap(([key, action]) => [
              <dt key={`${key}-k`}>{key}</dt>,
              <dd key={`${key}-v`}>{action}</dd>,
            ])}
          </dl>
        </section>
        <section className="panel panel-pad">
          <p className="meta-label">Data</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>API</h2>
          <p className="body-copy">
            Screens read runs, graphs, reports, and evaluations from the API. Nothing on these screens is stored only in the browser.
          </p>
        </section>
      </div>
    </div>
  );
}
