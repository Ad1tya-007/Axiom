const DEFAULT_BACKEND_API_BASE = "http://127.0.0.1:8000";

const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "authorization",
  "content-type",
  "cookie",
  "last-event-id",
  "origin",
  "referer",
  "user-agent",
  "x-forwarded-for",
  "x-forwarded-host",
  "x-forwarded-proto",
] as const;

const HOP_BY_HOP_RESPONSE_HEADERS = new Set([
  "connection",
  "content-encoding",
  "content-length",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "set-cookie",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);

const NO_BODY_STATUSES = new Set([204, 205, 301, 302, 303, 304, 307, 308]);

export function resolveBackendApiBase(
  env: Record<string, string | undefined> = process.env,
): string {
  const raw =
    env.BACKEND_API_BASE?.trim() ||
    env.NEXT_PUBLIC_API_BASE?.trim() ||
    DEFAULT_BACKEND_API_BASE;
  return raw.replace(/\/+$/, "");
}

export function buildUpstreamPath(segments: readonly string[]): string | null {
  if (segments.length === 0) return null;
  const encoded: string[] = [];
  for (const segment of segments) {
    if (
      !segment ||
      segment === "." ||
      segment === ".." ||
      segment.includes("/") ||
      segment.includes("\\")
    ) {
      return null;
    }
    encoded.push(encodeURIComponent(segment));
  }
  return `/api/${encoded.join("/")}`;
}

export function buildUpstreamUrl(
  backendBase: string,
  upstreamPath: string,
  search: string,
): string {
  const normalizedBase = backendBase.replace(/\/+$/, "");
  const normalizedPath = upstreamPath.startsWith("/") ? upstreamPath : `/${upstreamPath}`;
  return `${normalizedBase}${normalizedPath}${search}`;
}

export function buildForwardHeaders(incoming: Headers): Headers {
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = incoming.get(name);
    if (value !== null) {
      headers.set(name, value);
    }
  }
  return headers;
}

export function readSetCookieHeaders(headers: Headers): string[] {
  const maybeGetSetCookie = (headers as Headers & { getSetCookie?: () => string[] }).getSetCookie;
  if (typeof maybeGetSetCookie === "function") {
    return maybeGetSetCookie.call(headers);
  }
  const single = headers.get("set-cookie");
  return single ? [single] : [];
}

export function buildProxyResponseHeaders(upstreamHeaders: Headers): Headers {
  const headers = new Headers();
  upstreamHeaders.forEach((value, key) => {
    if (HOP_BY_HOP_RESPONSE_HEADERS.has(key.toLowerCase())) return;
    headers.append(key, value);
  });
  for (const cookie of readSetCookieHeaders(upstreamHeaders)) {
    headers.append("set-cookie", cookie);
  }
  headers.set("cache-control", "no-store");
  return headers;
}

export async function proxyRequest(
  request: Request,
  upstreamPath: string,
  options?: {
    fetchImpl?: typeof fetch;
    env?: Record<string, string | undefined>;
  },
): Promise<Response> {
  const fetchImpl = options?.fetchImpl ?? fetch;
  const backendBase = resolveBackendApiBase(options?.env);
  const incomingUrl = new URL(request.url);
  const upstreamUrl = buildUpstreamUrl(backendBase, upstreamPath, incomingUrl.search);
  const method = request.method.toUpperCase();
  const headers = buildForwardHeaders(request.headers);

  let body: ArrayBuffer | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const raw = await request.arrayBuffer();
    if (raw.byteLength > 0) {
      body = raw;
    }
  }

  let upstream: Response;
  try {
    upstream = await fetchImpl(upstreamUrl, {
      method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json(
      {
        error: {
          code: "upstream_unavailable",
          message: "The backend API is unreachable.",
        },
      },
      {
        status: 502,
        headers: { "cache-control": "no-store" },
      },
    );
  }

  const responseHeaders = buildProxyResponseHeaders(upstream.headers);
  if (method === "HEAD" || NO_BODY_STATUSES.has(upstream.status)) {
    return new Response(null, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}
