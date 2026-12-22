import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  DEFAULT_POST_AUTH_PATH,
  buildGoogleStartUrl,
  buildLoginUrl,
  canAccessNavItem,
  evaluateRouteAccess,
  getVisibleNavItems,
  isProtectedPath,
  isPublicSharePath,
  isPublicShellPath,
  oauthErrorMessage,
  sanitizeNextPath,
  shouldRedirectToLogin,
  userDisplayName,
  userInitials,
  validateClientPassword,
} from "../lib/auth-helpers.ts";
import {
  buildForwardHeaders,
  buildProxyResponseHeaders,
  buildUpstreamPath,
  buildUpstreamUrl,
  proxyRequest,
  resolveBackendApiBase,
} from "../lib/proxy-utils.ts";
import { buildEventsUrl, openRunEventStream } from "../lib/sse-stream.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");

test("sanitizeNextPath blocks open redirects and auth loops while preserving safe workspace paths", () => {
  assert.equal(sanitizeNextPath(null), DEFAULT_POST_AUTH_PATH);
  assert.equal(sanitizeNextPath(""), DEFAULT_POST_AUTH_PATH);
  assert.equal(sanitizeNextPath("https://evil.example/phish"), "/research");
  assert.equal(sanitizeNextPath("//evil.example/phish"), "/research");
  assert.equal(sanitizeNextPath("/\\evil.example"), "/research");
  assert.equal(sanitizeNextPath("/research\r\nSet-Cookie: a=1"), "/research");
  assert.equal(sanitizeNextPath("/login"), "/research");
  assert.equal(sanitizeNextPath("/signup?next=/research"), "/research");
  assert.equal(sanitizeNextPath("/forgot-password"), "/research");
  assert.equal(sanitizeNextPath("/reset-password?token=abc"), "/research");

  assert.equal(sanitizeNextPath("/research"), "/research");
  assert.equal(sanitizeNextPath("/runs/abc-123?node=critic"), "/runs/abc-123?node=critic");
  assert.equal(sanitizeNextPath("/evaluations"), "/evaluations");

  assert.equal(buildLoginUrl("/evaluations"), "/login?next=%2Fevaluations");
  assert.equal(buildLoginUrl("//evil.example"), "/login?next=%2Fresearch");
  assert.equal(buildGoogleStartUrl("/runs/123"), "/api/auth/google/start?next=%2Fruns%2F123");
  assert.equal(buildGoogleStartUrl("https://evil.example"), "/api/auth/google/start?next=%2Fresearch");
});

test("proxy.ts route redirect logic protects workspace routes and allows public/auth routes", () => {
  assert.equal(isProtectedPath("/research"), true);
  assert.equal(isProtectedPath("/runs"), true);
  assert.equal(isProtectedPath("/runs/run-1/report"), true);
  assert.equal(isProtectedPath("/evaluations"), true);
  assert.equal(isProtectedPath("/admin/guardrails"), true);
  assert.equal(isProtectedPath("/admin/billing"), true);
  assert.equal(isProtectedPath("/settings"), true);

  assert.equal(isProtectedPath("/"), false);
  assert.equal(isProtectedPath("/pricing"), false);
  assert.equal(isProtectedPath("/login"), false);
  assert.equal(isProtectedPath("/signup"), false);
  assert.equal(isProtectedPath("/forgot-password"), false);
  assert.equal(isProtectedPath("/reset-password"), false);
  assert.equal(isProtectedPath("/share/public-token"), false);

  assert.equal(isPublicShellPath("/"), true);
  assert.equal(isPublicShellPath("/pricing"), true);
  assert.equal(isPublicShellPath("/login"), true);
  assert.equal(isPublicShellPath("/research"), false);
  assert.equal(isPublicSharePath("/share/public-token"), true);
  assert.equal(isPublicShellPath("/share/public-token"), true);
  assert.equal(isPublicShellPath("/share"), true);
  assert.equal(shouldRedirectToLogin("/share/public-token", "", false), null);

  assert.equal(shouldRedirectToLogin("/research", "", false), "/login?next=%2Fresearch");
  assert.equal(
    shouldRedirectToLogin("/runs/abc-1", "?node=critic", false),
    "/login?next=%2Fruns%2Fabc-1%3Fnode%3Dcritic",
  );
  assert.equal(shouldRedirectToLogin("/evaluations", "", false), "/login?next=%2Fevaluations");
  assert.equal(
    shouldRedirectToLogin("/admin/guardrails", "", false),
    "/login?next=%2Fadmin%2Fguardrails",
  );
  assert.equal(shouldRedirectToLogin("/research", "", true), null);
  assert.equal(shouldRedirectToLogin("/", "", false), null);
  assert.equal(shouldRedirectToLogin("/login", "", false), null);
});

test("RBAC route access and nav filtering hide /evaluations for standard users and enforce admin-only access", () => {
  const regularUser = { role: "user" };
  const adminUser = { role: "admin" };

  const navItems = [
    { href: "/research", label: "Research" },
    { href: "/runs", label: "Runs" },
    { href: "/evaluations", label: "Evaluations", adminOnly: true },
  ];

  assert.deepEqual(
    getVisibleNavItems(navItems, regularUser).map((item) => item.href),
    ["/research", "/runs"],
  );
  assert.deepEqual(
    getVisibleNavItems(navItems, adminUser).map((item) => item.href),
    ["/research", "/runs", "/evaluations"],
  );
  assert.equal(canAccessNavItem({ adminOnly: true }, null), false);
  assert.equal(canAccessNavItem({ adminOnly: true }, regularUser), false);
  assert.equal(canAccessNavItem({ adminOnly: true }, adminUser), true);

  assert.equal(
    evaluateRouteAccess("/", { status: "unauthenticated", user: null }),
    "allow",
  );
  assert.equal(
    evaluateRouteAccess("/research", { status: "loading", user: null }),
    "loading",
  );
  assert.equal(
    evaluateRouteAccess("/research", { status: "unauthenticated", user: null }),
    "redirect_login",
  );
  assert.equal(
    evaluateRouteAccess("/research", { status: "authenticated", user: regularUser }),
    "allow",
  );
  assert.equal(
    evaluateRouteAccess("/evaluations", { status: "unauthenticated", user: null }),
    "redirect_login",
  );
  assert.equal(
    evaluateRouteAccess("/evaluations", { status: "authenticated", user: regularUser }),
    "forbidden",
  );
  assert.equal(
    evaluateRouteAccess("/evaluations", { status: "authenticated", user: adminUser }),
    "allow",
  );
  assert.equal(
    evaluateRouteAccess("/admin/guardrails", { status: "unauthenticated", user: null }),
    "redirect_login",
  );
  assert.equal(
    evaluateRouteAccess("/admin/guardrails", { status: "authenticated", user: regularUser }),
    "forbidden",
  );
  assert.equal(
    evaluateRouteAccess("/admin/guardrails", { status: "authenticated", user: adminUser }),
    "allow",
  );
  assert.equal(
    evaluateRouteAccess("/admin/billing", { status: "unauthenticated", user: null }),
    "redirect_login",
  );
  assert.equal(
    evaluateRouteAccess("/admin/billing", { status: "authenticated", user: regularUser }),
    "forbidden",
  );
  assert.equal(
    evaluateRouteAccess("/admin/billing", { status: "authenticated", user: adminUser }),
    "allow",
  );
});

test("proxy utilities resolve backend base, reject traversal, and preserve Set-Cookie, 302 redirects, and binary downloads", async () => {
  assert.equal(
    resolveBackendApiBase({
      BACKEND_API_BASE: "https://api.example.test///",
      NEXT_PUBLIC_API_BASE: "https://fallback.example.test",
    }),
    "https://api.example.test",
  );
  assert.equal(
    resolveBackendApiBase({ NEXT_PUBLIC_API_BASE: "https://public.example.test/" }),
    "https://public.example.test",
  );
  assert.equal(resolveBackendApiBase({}), "http://127.0.0.1:8000");

  assert.equal(buildUpstreamPath(["auth", "session"]), "/api/auth/session");
  assert.equal(buildUpstreamPath(["runs", "run-1", "trace", "download"]), "/api/runs/run-1/trace/download");
  assert.equal(buildUpstreamPath([]), null);
  assert.equal(buildUpstreamPath(["..", "etc", "passwd"]), null);
  assert.equal(buildUpstreamPath(["auth", "foo/bar"]), null);

  assert.equal(
    buildUpstreamUrl("https://api.example.test/", "/api/auth/google/start", "?next=%2Fresearch"),
    "https://api.example.test/api/auth/google/start?next=%2Fresearch",
  );

  const forward = buildForwardHeaders(
    new Headers({
      cookie: "axiom_session=tok123",
      origin: "https://use-axiom.vercel.app",
      "content-type": "application/json",
      host: "use-axiom.vercel.app",
      connection: "keep-alive",
      "transfer-encoding": "chunked",
    }),
  );
  assert.equal(forward.get("cookie"), "axiom_session=tok123");
  assert.equal(forward.get("origin"), "https://use-axiom.vercel.app");
  assert.equal(forward.get("host"), null);
  assert.equal(forward.get("connection"), null);
  assert.equal(forward.get("transfer-encoding"), null);

  // 1) Google OAuth 302 redirect with multiple Set-Cookie headers preserved without following redirects
  const capturedCalls = [];
  const oauthResponse = await proxyRequest(
    new Request("https://use-axiom.vercel.app/api/auth/google/callback?code=abc&state=xyz", {
      method: "GET",
      headers: {
        cookie: "axiom_oauth_tx=signed-tx",
        origin: "https://use-axiom.vercel.app",
      },
    }),
    "/api/auth/google/callback",
    {
      env: { BACKEND_API_BASE: "https://backend.example.test" },
      fetchImpl: async (url, init) => {
        capturedCalls.push({ url, init });
        const headers = new Headers({
          location: "/research",
          "content-encoding": "gzip",
        });
        headers.append("set-cookie", "axiom_oauth_tx=; Path=/api/auth/google; Max-Age=0; HttpOnly");
        headers.append("set-cookie", "axiom_session=new-session; Path=/; HttpOnly; SameSite=Lax; Secure");
        return new Response(null, { status: 302, headers });
      },
    },
  );
  assert.equal(capturedCalls.length, 1);
  assert.equal(
    capturedCalls[0].url,
    "https://backend.example.test/api/auth/google/callback?code=abc&state=xyz",
  );
  assert.equal(capturedCalls[0].init.redirect, "manual");
  assert.equal(oauthResponse.status, 302);
  assert.equal(oauthResponse.headers.get("location"), "/research");
  assert.equal(oauthResponse.headers.get("cache-control"), "no-store");
  assert.equal(oauthResponse.headers.get("content-encoding"), null);
  assert.deepEqual(oauthResponse.headers.getSetCookie(), [
    "axiom_oauth_tx=; Path=/api/auth/google; Max-Age=0; HttpOnly",
    "axiom_session=new-session; Path=/; HttpOnly; SameSite=Lax; Secure",
  ]);

  // 2) Trace JSON download preserves Content-Disposition and payload
  const traceBytes = new TextEncoder().encode(JSON.stringify({ run: { id: "run-1" } }));
  const downloadResponse = await proxyRequest(
    new Request("https://use-axiom.vercel.app/api/runs/run-1/trace/download", {
      method: "GET",
      headers: { cookie: "axiom_session=valid" },
    }),
    "/api/runs/run-1/trace/download",
    {
      env: { BACKEND_API_BASE: "https://backend.example.test" },
      fetchImpl: async () =>
        new Response(traceBytes, {
          status: 200,
          headers: {
            "content-type": "application/json; charset=utf-8",
            "content-disposition": 'attachment; filename="axiom-run-1-trace.json"',
          },
        }),
    },
  );
  assert.equal(downloadResponse.status, 200);
  assert.equal(
    downloadResponse.headers.get("content-disposition"),
    'attachment; filename="axiom-run-1-trace.json"',
  );
  assert.equal(downloadResponse.headers.get("cache-control"), "no-store");
  assert.deepEqual(await downloadResponse.json(), { run: { id: "run-1" } });

  // 3) Upstream failure returns 502 JSON with no-store
  const offlineResponse = await proxyRequest(
    new Request("https://use-axiom.vercel.app/api/health"),
    "/health",
    {
      env: { BACKEND_API_BASE: "https://backend.example.test" },
      fetchImpl: async () => {
        throw new Error("ECONNREFUSED");
      },
    },
  );
  assert.equal(offlineResponse.status, 502);
  assert.equal(offlineResponse.headers.get("cache-control"), "no-store");
  const offlineJson = await offlineResponse.json();
  assert.equal(offlineJson.error.code, "upstream_unavailable");

  // 4) buildProxyResponseHeaders strips hop-by-hop headers
  const stripped = buildProxyResponseHeaders(
    new Headers({
      connection: "keep-alive",
      "transfer-encoding": "chunked",
      "content-type": "text/markdown; charset=utf-8",
    }),
  );
  assert.equal(stripped.get("connection"), null);
  assert.equal(stripped.get("transfer-encoding"), null);
  assert.equal(stripped.get("content-type"), "text/markdown; charset=utf-8");
  assert.equal(stripped.get("cache-control"), "no-store");
});

test("ticketed SSE stream connects directly to Railway base and mints fresh tickets on reconnect", async () => {
  assert.equal(
    buildEventsUrl("https://axiom-api.up.railway.app/", "run-9", undefined, "tkt-1"),
    "https://axiom-api.up.railway.app/api/runs/run-9/events?ticket=tkt-1",
  );
  assert.equal(
    buildEventsUrl("https://axiom-api.up.railway.app", "run-9", 7, "tkt-2"),
    "https://axiom-api.up.railway.app/api/runs/run-9/events?after=7&ticket=tkt-2",
  );
  assert.equal(buildEventsUrl("", "run-9", 3, "tkt-3"), "/api/runs/run-9/events?after=3&ticket=tkt-3");

  const instances = [];
  class MockEventSource {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSED = 2;

    constructor(url) {
      this.url = url;
      this.readyState = MockEventSource.OPEN;
      this.listeners = new Map();
      this.onopen = null;
      this.onerror = null;
      this.closed = false;
      instances.push(this);
    }

    addEventListener(type, fn) {
      const list = this.listeners.get(type) ?? [];
      list.push(fn);
      this.listeners.set(type, list);
    }

    emit(type, payload) {
      for (const fn of this.listeners.get(type) ?? []) fn(payload);
    }

    close() {
      this.closed = true;
      this.readyState = MockEventSource.CLOSED;
    }
  }

  let ticketSeq = 0;
  const received = [];
  const stop = openRunEventStream(
    async (after) => {
      ticketSeq += 1;
      return buildEventsUrl("https://axiom-api.up.railway.app", "run-9", after, `ticket-${ticketSeq}`);
    },
    {
      onEvent: (event) => received.push(event),
      onOpen: () => {},
      onDisconnect: () => {},
    },
    { EventSourceImpl: MockEventSource, reconnectDelayMs: 10 },
  );

  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(instances.length, 1);
  assert.equal(
    instances[0].url,
    "https://axiom-api.up.railway.app/api/runs/run-9/events?ticket=ticket-1",
  );

  instances[0].emit("activity", {
    lastEventId: "4",
    data: JSON.stringify({ id: "4", at: "2026-12-20T10:00:00Z", severity: "info", message: "Task running." }),
  });
  assert.deepEqual(received.map((e) => e.id), ["4"]);

  // Simulate stream closure -> must request a fresh single-use ticket with ?after=4
  instances[0].readyState = MockEventSource.CLOSED;
  instances[0].onerror?.();
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.equal(instances.length, 2);
  assert.equal(
    instances[1].url,
    "https://axiom-api.up.railway.app/api/runs/run-9/events?after=4&ticket=ticket-2",
  );
  stop();
  assert.equal(instances[1].closed, true);

  // Stops without reconnecting when ticket minting fails with 401
  let attempts = 0;
  let disconnects = 0;
  const stopAuthErr = openRunEventStream(
    async () => {
      attempts += 1;
      const err = new Error("Unauthorized");
      err.status = 401;
      throw err;
    },
    {
      onEvent: () => {},
      onOpen: () => {},
      onDisconnect: () => {
        disconnects += 1;
      },
    },
    { EventSourceImpl: MockEventSource, reconnectDelayMs: 10 },
  );
  await new Promise((resolve) => setTimeout(resolve, 35));
  assert.equal(attempts, 1);
  assert.equal(disconnects, 1);
  stopAuthErr();
});

test("password validation, OAuth error copy, and display helpers work cleanly", () => {
  assert.notEqual(validateClientPassword("short"), null);
  assert.notEqual(validateClientPassword("        "), null);
  assert.notEqual(validateClientPassword("a".repeat(129)), null);
  assert.equal(validateClientPassword("valid-passphrase-123"), null);

  assert.match(oauthErrorMessage("oauth_failed") ?? "", /Google sign-in/i);
  assert.match(oauthErrorMessage("email_unverified") ?? "", /not verified/i);
  assert.equal(oauthErrorMessage(null), null);

  assert.equal(userDisplayName({ name: "Ada Lovelace", email: "ada@example.test" }), "Ada Lovelace");
  assert.equal(userDisplayName({ name: null, email: "researcher@example.test" }), "researcher");
  assert.equal(userInitials({ name: "Ada Lovelace", email: "ada@example.test" }), "AL");
  assert.equal(userInitials({ name: null, email: "researcher@example.test" }), "RE");
});

test("route wiring separates public homepage (/), migrated /research workspace, and admin-gated /evaluations", () => {
  const homePage = fs.readFileSync(path.join(frontendRoot, "app/page.tsx"), "utf8");
  assert.match(homePage, /LandingHome/);
  assert.doesNotMatch(homePage, /ResearchHome/);

  const researchPage = fs.readFileSync(path.join(frontendRoot, "app/research/page.tsx"), "utf8");
  assert.match(researchPage, /ResearchHome/);

  const evaluationsPage = fs.readFileSync(path.join(frontendRoot, "app/evaluations/page.tsx"), "utf8");
  assert.match(evaluationsPage, /RequireAdmin/);
  assert.match(evaluationsPage, /EvaluationsScreen/);

  const landingSource = fs.readFileSync(
    path.join(frontendRoot, "features/home/LandingHome.tsx"),
    "utf8",
  );
  assert.match(landingSource, /Research that survives failure\./);
  assert.match(landingSource, /\/signup/);
  assert.match(landingSource, /\/login/);
  assert.match(landingSource, /\/research/);
  assert.doesNotMatch(landingSource, /listRuns|getEvaluations/);

  const navSource = fs.readFileSync(path.join(frontendRoot, "components/shell/nav.ts"), "utf8");
  assert.match(navSource, /href:\s*"\/research"/);
  assert.match(navSource, /adminOnly:\s*true/);
});
