"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AuthCardLayout } from "@/features/auth/AuthCardLayout";
import { GoogleAuthButton } from "@/features/auth/GoogleAuthButton";
import { useAuth } from "@/lib/auth";
import {
  DEFAULT_POST_AUTH_PATH,
  sanitizeNextPath,
  validateClientPassword,
} from "@/lib/auth-helpers";

export function SignupForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { status, googleOAuthEnabled, signup } = useAuth();

  const rawNext = searchParams.get("next");
  const nextPath = sanitizeNextPath(rawNext, DEFAULT_POST_AUTH_PATH);

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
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
    if (!trimmedEmail) {
      setError("Enter a valid email address.");
      return;
    }

    const passwordError = validateClientPassword(password);
    if (passwordError) {
      setError(passwordError);
      return;
    }

    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      await signup({
        email: trimmedEmail,
        password,
        name: name.trim() || undefined,
      });
      router.replace(nextPath);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create your account.");
    } finally {
      setSubmitting(false);
    }
  }

  const loginHref =
    rawNext && nextPath !== DEFAULT_POST_AUTH_PATH
      ? `/login?next=${encodeURIComponent(nextPath)}`
      : "/login";

  return (
    <AuthCardLayout
      eyebrow="Get started"
      title="Create your Axiom workspace"
      subtitle="Run durable multi-agent investigations with human approval gates and citation lineage."
      footer={
        <p className="auth-footer-copy">
          Already have an account?{" "}
          <Link href={loginHref} className="auth-link">
            Sign in
          </Link>
        </p>
      }
    >
      <GoogleAuthButton
        enabled={googleOAuthEnabled}
        nextPath={nextPath}
        label="Continue with Google"
      />

      <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div className="field">
          <label className="meta-label" htmlFor="signup-name">
            Display name <span style={{ opacity: 0.7 }}>(optional)</span>
          </label>
          <input
            id="signup-name"
            type="text"
            autoComplete="name"
            className="auth-input"
            placeholder="Ada Lovelace"
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>

        <div className="field">
          <label className="meta-label" htmlFor="signup-email">
            Email
          </label>
          <input
            id="signup-email"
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
          <label className="meta-label" htmlFor="signup-password">
            Password
          </label>
          <input
            id="signup-password"
            type="password"
            autoComplete="new-password"
            className="auth-input"
            placeholder="At least 8 characters"
            minLength={8}
            maxLength={128}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <span className="meta">8–128 characters. 12+ characters recommended.</span>
        </div>

        <div className="field">
          <label className="meta-label" htmlFor="signup-confirm-password">
            Confirm password
          </label>
          <input
            id="signup-confirm-password"
            type="password"
            autoComplete="new-password"
            className="auth-input"
            placeholder="Repeat your password"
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
          {submitting ? "Creating account…" : "Create account"}
        </button>
      </form>
    </AuthCardLayout>
  );
}
