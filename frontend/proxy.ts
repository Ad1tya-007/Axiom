import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE_NAME, shouldRedirectToLogin } from "@/lib/auth-helpers";

export function proxy(request: NextRequest) {
  const cookieName = process.env.SESSION_COOKIE_NAME?.trim() || SESSION_COOKIE_NAME;
  const hasSessionCookie = Boolean(request.cookies.get(cookieName)?.value);
  const redirectTarget = shouldRedirectToLogin(
    request.nextUrl.pathname,
    request.nextUrl.search,
    hasSessionCookie,
  );
  if (redirectTarget) {
    return NextResponse.redirect(new URL(redirectTarget, request.url));
  }
  return NextResponse.next();
}

export const config = {
  matcher: [
    "/research/:path*",
    "/runs/:path*",
    "/evaluations/:path*",
    "/admin/:path*",
    "/settings/:path*",
  ],
};
