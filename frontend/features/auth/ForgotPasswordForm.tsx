"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { AuthCardLayout } from "@/features/auth/AuthCardLayout";
import { forgotPassword } from "@/lib/api";

export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [sentMessage, setSentMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const trimmed = email.trim();
    if (!trimmed) {
      setError("Enter your email address.");
      return;
    }

    setSubmitting(true);
    try {
      const result = await forgotPassword({ email: trimmed });
      setSentMessage(
        result.message ||
          "If an account exists for that email, a password reset link has been sent.",
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not process the reset request right now.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCardLayout
      eyebrow="Account recovery"
      title="Reset your password"
      subtitle="Enter the email associated with your account and we will send a single-use reset link."
      footer={
        <p className="auth-footer-copy">
          Remembered your password?{" "}
          <Link href="/login" className="auth-link">
            Back to sign in
          </Link>
        </p>
      }
    >
      {sentMessage ? (
        <div className="stack-md">
          <p className="banner banner-success" role="status" style={{ margin: 0 }}>
            {sentMessage}
          </p>
          <p className="body-copy" style={{ margin: 0 }}>
            The link expires in 30 minutes and can only be used once. Check your spam folder if you
            do not see it within a couple of minutes.
          </p>
          <Link href="/login" className="btn auth-submit-btn">
            Return to sign in
          </Link>
        </div>
      ) : (
        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
          <div className="field">
            <label className="meta-label" htmlFor="forgot-email">
              Email
            </label>
            <input
              id="forgot-email"
              type="email"
              autoComplete="email"
              className="auth-input"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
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
            {submitting ? "Sending reset link…" : "Send reset link"}
          </button>
        </form>
      )}
    </AuthCardLayout>
  );
}
