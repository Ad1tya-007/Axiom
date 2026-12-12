"use client";

import { usePreference } from "@ui-sdk/react/preferences";
import { SegmentedControl, SegmentedControlIndicator, SegmentedControlItem } from "@ui-sdk/react/segmented-control";
import { PageHeader } from "@/components/ui/PageHeader";
import { modelOptions } from "@/lib/formatters";
import { sidebarPreference, themePreference, type SidebarMode, type ThemeMode } from "@/lib/preferences";
import { useWorkspace } from "@/lib/workspace";

const shortcuts = [
  ["Command or Ctrl K", "Open the command palette"],
  ["Command or Ctrl Enter", "Submit research question from the composer"],
  ["Arrow keys", "Move in menus, tabs, and segmented controls"],
  ["Enter", "Choose a menu item or activate a control"],
  ["Escape", "Close the palette, a menu, or a drawer"],
];

export function SettingsScreen() {
  const { health } = useWorkspace();
  const { value: theme } = usePreference(themePreference);
  const { value: sidebarMode } = usePreference(sidebarPreference);
  const demo = health?.demoMode !== false;
  const provider = health?.provider ?? "demo";

  return (
    <div className="page">
      <div className="settings-grid">
        <PageHeader
          title="Settings"
          subtitle="Appearance preferences are stored locally in this browser. Runs and reports are stored by the API."
        />

        <section className="panel panel-pad">
          <p className="meta-label">Appearance</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>
            Theme & navigation
          </h2>
          <p className="body-copy" style={{ marginTop: 6 }}>
            Choose between the warm paper light surface and the obsidian dark surface, or pin the left navigation sidebar as a slim icon rail.
          </p>
          <div className="settings-controls-row">
            <div className="field">
              <span className="meta-label" id="theme-setting-label">
                Color theme
              </span>
              <SegmentedControl
                aria-labelledby="theme-setting-label"
                value={theme}
                onValueChange={(value) => {
                  if (value === "light" || value === "dark") {
                    themePreference.set(value as ThemeMode);
                  }
                }}
              >
                <SegmentedControlIndicator />
                <SegmentedControlItem value="light">Light</SegmentedControlItem>
                <SegmentedControlItem value="dark">Dark</SegmentedControlItem>
              </SegmentedControl>
            </div>
            <div className="field">
              <span className="meta-label" id="sidebar-setting-label">
                Desktop sidebar
              </span>
              <SegmentedControl
                aria-labelledby="sidebar-setting-label"
                value={sidebarMode}
                onValueChange={(value) => {
                  if (value === "expanded" || value === "collapsed") {
                    sidebarPreference.set(value as SidebarMode);
                  }
                }}
              >
                <SegmentedControlIndicator />
                <SegmentedControlItem value="expanded">Expanded</SegmentedControlItem>
                <SegmentedControlItem value="collapsed">Slim rail</SegmentedControlItem>
              </SegmentedControl>
            </div>
          </div>
        </section>

        <section className="panel panel-pad">
          <p className="meta-label">Mode</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>
            {demo ? "Demo mode is on" : "Demo mode is off"}
          </h2>
          <p className="body-copy" style={{ marginTop: 6 }}>
            {demo
              ? "Model and search calls are simulated. The sidebar chip stays visible while /health reports demoMode."
              : "Live providers are selected. The demo chip is hidden."}{" "}
            The provider reported by /health is {provider}. Runs you start from Research are sent to the API.
          </p>
        </section>

        <section className="panel panel-pad">
          <p className="meta-label">Models</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>
            Per-run OpenAI model selection
          </h2>
          <p className="body-copy" style={{ marginTop: 6 }}>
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
          <p className="meta-label">Keyboard</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>
            Shortcuts
          </h2>
          <dl className="kv" style={{ marginTop: 12, gridTemplateColumns: "180px 1fr" }}>
            {shortcuts.flatMap(([key, action]) => [
              <dt key={`${key}-k`}>{key}</dt>,
              <dd key={`${key}-v`}>{action}</dd>,
            ])}
          </dl>
        </section>

        <section className="panel panel-pad">
          <p className="meta-label">Data</p>
          <h2 className="section-heading" style={{ marginTop: 6 }}>
            API
          </h2>
          <p className="body-copy" style={{ marginTop: 6 }}>
            Screens read runs, graphs, reports, and evaluations from the API. Nothing on these screens is stored only in the browser.
          </p>
        </section>
      </div>
    </div>
  );
}
