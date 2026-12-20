"use client";

import { Suspense, useState, type FormEvent } from "react";
import { usePreference } from "@ui-sdk/react/preferences";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import { KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { PageHeader } from "@/components/ui/PageHeader";
import { BillingSection } from "@/features/settings/BillingSection";
import { changePassword } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  userDisplayName,
  userInitials,
  validateClientPassword,
} from "@/lib/auth-helpers";
import { modelOptions } from "@/lib/formatters";
import {
  sidebarPreference,
  themePreference,
  type SidebarMode,
  type ThemeMode,
} from "@/lib/preferences";
import { useWorkspace } from "@/lib/workspace";

const shortcuts = [
  ["Command or Ctrl K", "Open the command palette"],
  ["Command or Ctrl Enter", "Submit research question from the composer"],
  ["Arrow keys", "Move in menus, tabs, and segmented controls"],
  ["Enter", "Choose a menu item or activate a control"],
  ["Escape", "Close the palette, a menu, or a drawer"],
];

function formatProviderLabel(provider: string): string {
  if (provider === "password") return "Email & password";
  if (provider === "google") return "Google";
  return provider;
}

export function SettingsScreen() {
  const { user, isAdmin, logout, refreshSession } = useAuth();
  const { health } = useWorkspace();
  const { value: theme } = usePreference(themePreference);
  const { value: sidebarMode } = usePreference(sidebarPreference);
  const demo = health?.demoMode !== false;
  const provider = health?.provider ?? "demo";

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState("");
  const [passwordSuccess, setPasswordSuccess] = useState("");

  async function handlePasswordSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPasswordError("");
    setPasswordSuccess("");

    if (user?.hasPassword && !currentPassword) {
      setPasswordError("Enter your current password.");
      return;
    }

    const validationError = validateClientPassword(newPassword);
    if (validationError) {
      setPasswordError(validationError);
      return;
    }

    if (newPassword !== confirmPassword) {
      setPasswordError("New passwords do not match.");
      return;
    }

    setSavingPassword(true);
    try {
      await changePassword({
        currentPassword: user?.hasPassword ? currentPassword : undefined,
        newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      await refreshSession();
      setPasswordSuccess(
        user?.hasPassword
          ? "Password updated. Other active sessions have been signed out."
          : "Password set. You can now sign in with email and password as well.",
      );
    } catch (error) {
      setPasswordError(
        error instanceof Error ? error.message : "Could not update password.",
      );
    } finally {
      setSavingPassword(false);
    }
  }

  return (
    <div className="page">
      <div className="settings-grid">
        <PageHeader
          title="Settings"
          subtitle="Manage your account, password, and local browser appearance preferences."
        />

        {user ? (
          <section className="panel panel-pad">
            <div className="settings-account-head">
              <div className="settings-account-identity">
                <span className="account-avatar account-avatar-lg" aria-hidden="true">
                  {userInitials(user)}
                </span>
                <div>
                  <div className="settings-account-title-row">
                    <h2 className="section-heading">{userDisplayName(user)}</h2>
                    <span className={`role-pill${isAdmin ? " role-pill-admin" : ""}`}>
                      {isAdmin ? (
                        <>
                          <ShieldCheck aria-hidden="true" width={11} height={11} />
                          Admin
                        </>
                      ) : (
                        "User"
                      )}
                    </span>
                  </div>
                  <p className="meta" style={{ marginTop: 2 }}>
                    {user.email}
                  </p>
                </div>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void logout()}
              >
                <LogOut aria-hidden="true" />
                Sign out
              </button>
            </div>

            <dl className="kv" style={{ marginTop: 14, gridTemplateColumns: "180px 1fr" }}>
              <dt>Role</dt>
              <dd>
                {isAdmin
                  ? "Administrator (full workspace + benchmark evaluations)"
                  : "Standard user (private research workspace)"}
              </dd>
              <dt>Sign-in methods</dt>
              <dd>
                {user.providers.length > 0
                  ? user.providers.map(formatProviderLabel).join(", ")
                  : "Email & password"}
              </dd>
            </dl>

            <div className="settings-password-section">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <KeyRound aria-hidden="true" width={15} height={15} style={{ color: "var(--signal)" }} />
                <h3 className="section-heading">
                  {user.hasPassword ? "Change password" : "Set a password"}
                </h3>
              </div>
              <p className="body-copy" style={{ marginTop: 4 }}>
                {user.hasPassword
                  ? "Rotating your password immediately revokes all other active sessions on other browsers or devices."
                  : "Your account currently signs in with Google. Add a password if you also want to sign in with email."}
              </p>

              <form className="settings-password-form" onSubmit={(e) => void handlePasswordSubmit(e)} noValidate>
                {user.hasPassword ? (
                  <div className="field">
                    <label className="meta-label" htmlFor="settings-current-password">
                      Current password
                    </label>
                    <input
                      id="settings-current-password"
                      type="password"
                      autoComplete="current-password"
                      className="auth-input"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      required
                    />
                  </div>
                ) : null}

                <div className="settings-password-row">
                  <div className="field">
                    <label className="meta-label" htmlFor="settings-new-password">
                      New password
                    </label>
                    <input
                      id="settings-new-password"
                      type="password"
                      autoComplete="new-password"
                      className="auth-input"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      minLength={8}
                      maxLength={128}
                      required
                    />
                  </div>

                  <div className="field">
                    <label className="meta-label" htmlFor="settings-confirm-password">
                      Confirm new password
                    </label>
                    <input
                      id="settings-confirm-password"
                      type="password"
                      autoComplete="new-password"
                      className="auth-input"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      minLength={8}
                      maxLength={128}
                      required
                    />
                  </div>
                </div>

                <p className="meta" style={{ margin: 0 }}>
                  Use at least 8 characters (12+ recommended).
                </p>

                {passwordError ? (
                  <p className="banner banner-error" style={{ margin: 0 }} role="alert">
                    {passwordError}
                  </p>
                ) : null}

                {passwordSuccess ? (
                  <p className="banner banner-success" style={{ margin: 0 }} role="status">
                    {passwordSuccess}
                  </p>
                ) : null}

                <div>
                  <button
                    type="submit"
                    className="btn btn-primary"
                    disabled={savingPassword}
                  >
                    {savingPassword
                      ? "Updating password…"
                      : user.hasPassword
                        ? "Update password"
                        : "Set password"}
                  </button>
                </div>
              </form>
            </div>
          </section>
        ) : null}

        {user ? (
          <Suspense fallback={null}>
            <BillingSection />
          </Suspense>
        ) : null}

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
              ? "Model and search calls are simulated. The sidebar chip stays visible while /api/health reports demoMode."
              : "Live providers are selected. The demo chip is hidden."}{" "}
            The provider reported by /api/health is {provider}. Runs you start from Research are sent to the API.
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
            Screens read runs, graphs, reports, and traces through the same-origin API proxy. Nothing on these screens is stored only in the browser.
          </p>
        </section>
      </div>
    </div>
  );
}
