"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ShieldAlert } from "lucide-react";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import {
  getAuthSession,
  loginWithEmail,
  logoutSession,
  signupWithEmail,
  subscribeUnauthorized,
} from "@/lib/api";
import {
  buildLoginUrl,
  evaluateRouteAccess,
  isProtectedPath,
} from "@/lib/auth-helpers";
import type { AuthSession, AuthUser } from "@/lib/types";

type AuthStatus = "loading" | "authenticated" | "unauthenticated";

type AuthContextValue = {
  status: AuthStatus;
  user: AuthUser | null;
  isAdmin: boolean;
  googleOAuthEnabled: boolean;
  refreshSession: () => Promise<AuthSession | null>;
  login: (input: { email: string; password: string }) => Promise<AuthUser>;
  signup: (input: {
    email: string;
    password: string;
    name?: string;
  }) => Promise<AuthUser>;
  logout: () => Promise<void>;
  clearLocalSession: () => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

const sessionClearedListeners = new Set<() => void>();

export function onSessionCleared(listener: () => void) {
  sessionClearedListeners.add(listener);
  return () => {
    sessionClearedListeners.delete(listener);
  };
}

function notifySessionCleared() {
  sessionClearedListeners.forEach((listener) => listener());
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [googleOAuthEnabled, setGoogleOAuthEnabled] = useState(false);

  const clearLocalSession = useCallback(() => {
    setUser(null);
    setStatus("unauthenticated");
    notifySessionCleared();
  }, []);

  const refreshSession = useCallback(async (): Promise<AuthSession | null> => {
    try {
      const session = await getAuthSession();
      setGoogleOAuthEnabled(Boolean(session.googleOAuthEnabled));
      if (session.authenticated && session.user) {
        setUser(session.user);
        setStatus("authenticated");
      } else {
        setUser(null);
        setStatus("unauthenticated");
        notifySessionCleared();
      }
      return session;
    } catch {
      setUser(null);
      setStatus("unauthenticated");
      return null;
    }
  }, []);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const session = await getAuthSession();
        if (!active) return;
        setGoogleOAuthEnabled(Boolean(session.googleOAuthEnabled));
        if (session.authenticated && session.user) {
          setUser(session.user);
          setStatus("authenticated");
        } else {
          setUser(null);
          setStatus("unauthenticated");
        }
      } catch {
        if (!active) return;
        setUser(null);
        setStatus("unauthenticated");
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    return subscribeUnauthorized(() => {
      clearLocalSession();
      if (isProtectedPath(pathname)) {
        const search = typeof window !== "undefined" ? window.location.search : "";
        router.replace(buildLoginUrl(`${pathname}${search}`));
      }
    });
  }, [clearLocalSession, pathname, router]);

  const login = useCallback(
    async (input: { email: string; password: string }): Promise<AuthUser> => {
      const result = await loginWithEmail(input);
      setUser(result.user);
      setStatus("authenticated");
      return result.user;
    },
    [],
  );

  const signup = useCallback(
    async (input: {
      email: string;
      password: string;
      name?: string;
    }): Promise<AuthUser> => {
      const result = await signupWithEmail(input);
      setUser(result.user);
      setStatus("authenticated");
      return result.user;
    },
    [],
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await logoutSession();
    } catch {
      /* Even if the session was already invalidated, clear client state cleanly. */
    } finally {
      clearLocalSession();
      router.replace("/login");
    }
  }, [clearLocalSession, router]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      isAdmin: user?.role === "admin",
      googleOAuthEnabled,
      refreshSession,
      login,
      signup,
      logout,
      clearLocalSession,
    }),
    [
      clearLocalSession,
      googleOAuthEnabled,
      login,
      logout,
      refreshSession,
      signup,
      status,
      user,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const decision = evaluateRouteAccess(pathname, { status, user });

  useEffect(() => {
    if (decision === "redirect_login") {
      const search = typeof window !== "undefined" ? window.location.search : "";
      router.replace(buildLoginUrl(`${pathname}${search}`));
    }
  }, [decision, pathname, router]);

  if (decision === "loading") {
    return (
      <div className="auth-guard-screen">
        <LoadingSkeleton label="Checking session" />
      </div>
    );
  }

  if (decision === "redirect_login") {
    return (
      <div className="auth-guard-screen">
        <p className="meta">Redirecting to sign in…</p>
      </div>
    );
  }

  return <>{children}</>;
}

export function RequireAdmin({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const decision = evaluateRouteAccess(pathname, { status, user });

  useEffect(() => {
    if (decision === "redirect_login") {
      const search = typeof window !== "undefined" ? window.location.search : "";
      router.replace(buildLoginUrl(`${pathname}${search}`));
    }
  }, [decision, pathname, router]);

  if (decision === "loading") {
    return (
      <div className="page">
        <LoadingSkeleton label="Checking permissions" />
      </div>
    );
  }

  if (decision === "redirect_login") {
    return (
      <div className="page">
        <p className="meta">Redirecting to sign in…</p>
      </div>
    );
  }

  if (decision === "forbidden") {
    return (
      <div className="page">
        <section className="panel panel-pad forbidden-card" role="alert" aria-labelledby="forbidden-heading">
          <div className="forbidden-icon" aria-hidden="true">
            <ShieldAlert width={20} height={20} />
          </div>
          <p className="meta-label">403 · Access restricted</p>
          <h1 id="forbidden-heading" className="page-title" style={{ marginTop: 6 }}>
            Administrator access required
          </h1>
          <p className="body-copy" style={{ marginTop: 8, maxWidth: "48ch" }}>
            Benchmark suites and system-wide evaluations are restricted to administrator accounts.
            Your personal research runs and reports remain available in the Research workspace.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 18 }}>
            <Link href="/research" className="btn btn-primary">
              Back to Research
            </Link>
            <Link href="/runs" className="btn">
              View my runs
            </Link>
          </div>
        </section>
      </div>
    );
  }

  return <>{children}</>;
}
