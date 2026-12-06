"use client";

import { SegmentedControl, SegmentedControlIndicator, SegmentedControlItem } from "@ui-sdk/react/segmented-control";
import { PageHeader } from "@/components/ui/PageHeader";

const shortcuts = [
  ["Command or Ctrl K", "Open the command palette"],
  ["Arrow keys", "Move in menus, tabs, and the depth control"],
  ["Enter", "Choose a menu item or resize-handle collapse where a panel allows it"],
  ["Escape", "Close the palette, a menu, or a drawer"],
];

export function SettingsScreen() {
  return (
    <div className="page">
      <div className="settings-grid">
        <PageHeader
          title="Settings"
          subtitle="This build is a fixture workspace. There is no account, and no provider is configured."
        />
        <section className="panel panel-pad">
          <p className="meta-label">Mode</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>Demo mode is on</h2>
          <p className="body-copy">
            The indicator in the sidebar stays visible because every model and search call would be simulated. Runs you start from Research are stored in this browser only. Pause, resume, cancel, and approval update that preview. They do not reach a worker.
          </p>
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
          <h2 className="section-heading" style={{ marginTop: 6 }}>Fixtures, then an API later</h2>
          <p className="body-copy">
            Screens read runs, graphs, reports, and evaluations through the workspace hook. That hook currently returns typed fixtures plus local preview state. Replacing the fixture reads with API responses should not require redrawing the screens.
          </p>
        </section>
      </div>
    </div>
  );
}
