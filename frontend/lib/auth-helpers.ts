import type { AuthUser } from "./types";

export const DEFAULT_POST_AUTH_PATH = "/research";
export const SESSION_COOKIE_NAME = "axiom_session";

export const PROTECTED_PATH_PREFIXES = [
  "/research",
  "/runs",
  "/evaluations",
  "/admin",
  "/settings",
] as const;

export const PUBLIC_SHELL_PATHS = [
  "/",
  "/pricing",
  "/login",
  "/signup",
  "/forgot-password",
  "/reset-password",
] as const;

const AUTH_ENTRY_PATHS = new Set([
  "/login",
  "/signup",
  "/forgot-password",
  "/reset-password",
]);

const MAX_NEXT_LENGTH = 512;

export function sanitizeNextPath(
  raw: string | null | undefined,
  fallback: string = DEFAULT_POST_AUTH_PATH,
): string {
  if (!raw) return fallback;
  const candidate = raw.trim();
  if (
    !candidate ||
    candidate.length > MAX_NEXT_LENGTH ||
    !candidate.startsWith("/") ||
    candidate.startsWith("//") ||
    candidate.includes("\\")
  ) {
    return fallback;
  }
  for (let i = 0; i < candidate.length; i += 1) {
    const code = candidate.charCodeAt(i);
    if (code < 32 || code === 127) return fallback;
  }
  try {
    const parsed = new URL(candidate, "https://axiom.invalid");
    if (parsed.origin !== "https://axiom.invalid") return fallback;
    if (!parsed.pathname.startsWith("/") || parsed.pathname.startsWith("//")) {
      return fallback;
    }
    if (AUTH_ENTRY_PATHS.has(parsed.pathname)) {
      return fallback;
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return fallback;
  }
}

export function isProtectedPath(pathname: string): boolean {
  return PROTECTED_PATH_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

export function isAdminPath(pathname: string): boolean {
  return (
    pathname === "/evaluations" ||
    pathname.startsWith("/evaluations/") ||
    pathname === "/admin" ||
    pathname.startsWith("/admin/")
  );
}

export function isPublicSharePath(pathname: string): boolean {
  return pathname === "/share" || pathname.startsWith("/share/");
}

export function isPublicShellPath(pathname: string): boolean {
  return (
    (PUBLIC_SHELL_PATHS as readonly string[]).includes(pathname) ||
    isPublicSharePath(pathname)
  );
}

export function buildLoginUrl(nextPath?: string | null): string {
  if (!nextPath) return "/login";
  const safe = sanitizeNextPath(nextPath, DEFAULT_POST_AUTH_PATH);
  return `/login?next=${encodeURIComponent(safe)}`;
}

export function buildGoogleStartUrl(nextPath?: string | null): string {
  const safe = sanitizeNextPath(nextPath, DEFAULT_POST_AUTH_PATH);
  return `/api/auth/google/start?next=${encodeURIComponent(safe)}`;
}

export function shouldRedirectToLogin(
  pathname: string,
  search: string,
  hasSessionCookie: boolean,
): string | null {
  if (!isProtectedPath(pathname) || hasSessionCookie) {
    return null;
  }
  return buildLoginUrl(`${pathname}${search}`);
}

export function canAccessNavItem(
  item: { adminOnly?: boolean },
  user: Pick<AuthUser, "role"> | null | undefined,
): boolean {
  if (!item.adminOnly) return true;
  return user?.role === "admin";
}

export function getVisibleNavItems<T extends { adminOnly?: boolean }>(
  items: readonly T[],
  user: Pick<AuthUser, "role"> | null | undefined,
): T[] {
  return items.filter((item) => canAccessNavItem(item, user));
}

export type RouteAccessDecision =
  | "loading"
  | "allow"
  | "redirect_login"
  | "forbidden";

export function evaluateRouteAccess(
  pathname: string,
  auth: {
    status: "loading" | "authenticated" | "unauthenticated";
    user: Pick<AuthUser, "role"> | null;
  },
): RouteAccessDecision {
  if (!isProtectedPath(pathname)) return "allow";
  if (auth.status === "loading") return "loading";
  if (auth.status !== "authenticated" || !auth.user) return "redirect_login";
  if (isAdminPath(pathname) && auth.user.role !== "admin") return "forbidden";
  return "allow";
}

export function oauthErrorMessage(errorCode: string | null | undefined): string | null {
  if (!errorCode) return null;
  switch (errorCode) {
    case "oauth_failed":
      return "Google sign-in could not be completed. Please try again or sign in with email.";
    case "email_unverified":
      return "Your Google account email is not verified. Verify it with Google or sign in with email.";
    case "google_oauth_disabled":
      return "Google sign-in is currently disabled.";
    default:
      return "Sign-in could not be completed. Please try again.";
  }
}

export function validateClientPassword(password: string): string | null {
  if (password.length < 8) {
    return "Password must be at least 8 characters long.";
  }
  if (password.length > 128) {
    return "Password must be at most 128 characters long.";
  }
  if (!password.trim()) {
    return "Password cannot be only whitespace.";
  }
  return null;
}

export function userDisplayName(user: Pick<AuthUser, "name" | "email"> | null): string {
  if (!user) return "";
  if (user.name && user.name.trim()) return user.name.trim();
  const prefix = user.email.split("@")[0];
  return prefix || user.email;
}

export function userInitials(user: Pick<AuthUser, "name" | "email"> | null): string {
  const label = userDisplayName(user);
  if (!label) return "?";
  const parts = label.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return label.slice(0, 2).toUpperCase();
}
