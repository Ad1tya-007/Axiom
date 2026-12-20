"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AuthCardLayout } from "@/features/auth/AuthCardLayout";
import { GoogleAuthButton } from "@/features/auth/GoogleAuthButton";
import { useAuth } from "@/lib/auth";
import {
  DEFAULT_POST_AUTH_PATH,
  oauthErrorMessage,
  sanitizeNextPath,
} from "@/lib/auth-helpers";

export function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { status, googleOAuthEnabled, login } = useAuth();

  const rawNext = searchParams.get("next");
  const nextPath = sanitizeNextPath(rawNext, DEFAULT_POST_AUTH_PATH);
  const queryError = oauthErrorMessage(searchParams.get("error"));
  const resetSuccess = searchParams.get("reset") === "success";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (status === "authenticated") {
      router.replace(nextPath);
    }
  }, [nextPath, router, status]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setError("Enter both your email address and password.");
      return;
    }

    setSubmitting(true);
    try {
      await login({ email: trimmedEmail, password });
      router.replace(nextPath);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid email or password.");
    } finally {
      setSubmitting(false);
    }
  }

  const signupHref =
    rawNext && nextPath !== DEFAULT_POST_AUTH_PATH
      ? `/signup?next=${encodeURIComponent(nextPath)}`
      : "/signup";

  return (
    <AuthCardLayout
      eyebrow="Sign in"
      title="Return to your research"
      subtitle="Access your private runs, approval gates, and cited synthesis reports."
      footer={
        <p className="auth-footer-copy">
          New to Axiom?{" "}
          <Link href={signupHref} className="auth-link">
            Create an account
          </Link>
        </p>
      }
    >
      {resetSuccess ? (
        <p className="banner banner-success" role="status" style={{ margin: 0 }}>
          Your password has been updated. Sign in with your new password.
        </p>
      ) : null}

      {queryError ? (
        <p className="banner banner-error" role="alert" style={{ margin: 0 }}>
          {queryError}
        </p>
      ) : null}

      <GoogleAuthButton enabled={googleOAuthEnabled} nextPath={nextPath} />

      <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div className="field">
          <label className="meta-label" htmlFor="login-email">
            Email
          </label>
          <input
            id="login-email"
            type="email"
            autoComplete="email"
            className="auth-input"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>

        <div className="field">
          <div className="auth-label-row">
            <label className="meta-label" htmlFor="login-password">
              Password
            </label>
            <Link href="/forgot-password" className="auth-inline-link">
              Forgot password?
            </Link>
          </div>
          <input
            id="login-password"
            type="password"
            autoComplete="current-password"
            className="auth-input"
            placeholder="Enter your password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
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
          {submitting ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </AuthCardLayout>
  );
}
