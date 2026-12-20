"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { AuthCardLayout } from "@/features/auth/AuthCardLayout";
import { resetPassword } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { validateClientPassword } from "@/lib/auth-helpers";

export function ResetPasswordForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { clearLocalSession } = useAuth();
  const token = (searchParams.get("token") ?? "").trim();

  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    const validationError = validateClientPassword(newPassword);
    if (validationError) {
      setError(validationError);
      return;
    }

    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      await resetPassword({ token, newPassword });
      clearLocalSession();
      router.replace("/login?reset=success");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Reset link is invalid or has expired.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCardLayout
      eyebrow="Account recovery"
      title="Choose a new password"
      subtitle="Completing a password reset signs out all active sessions across devices."
      footer={
        <p className="auth-footer-copy">
          Need a fresh link?{" "}
          <Link href="/forgot-password" className="auth-link">
            Request another reset
          </Link>
        </p>
      }
    >
      {!token ? (
        <div className="stack-md">
          <p className="banner banner-error" role="alert" style={{ margin: 0 }}>
            This password reset link is missing a valid token or has expired.
          </p>
          <Link href="/forgot-password" className="btn btn-primary auth-submit-btn">
            Request a new reset link
          </Link>
        </div>
      ) : (
        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
          <div className="field">
            <label className="meta-label" htmlFor="reset-new-password">
              New password
            </label>
            <input
              id="reset-new-password"
              type="password"
              autoComplete="new-password"
              className="auth-input"
              placeholder="At least 8 characters"
              minLength={8}
              maxLength={128}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
            />
            <span className="meta">8–128 characters. 12+ characters recommended.</span>
          </div>

          <div className="field">
            <label className="meta-label" htmlFor="reset-confirm-password">
              Confirm new password
            </label>
            <input
              id="reset-confirm-password"
              type="password"
              autoComplete="new-password"
              className="auth-input"
              placeholder="Repeat your new password"
              minLength={8}
              maxLength={128}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
            />
          </div>

          {error ? (
            <p className="banner banner-error" role="alert" style={{ margin: 0 }}>
              {error}
            </p>
          ) : null}

          <button
            type="submit"
            className="btn btn-primary auth-submit-btn"
            disabled={submitting}
          >
            {submitting ? "Updating password…" : "Reset password"}
          </button>
        </form>
      )}
    </AuthCardLayout>
  );
}
