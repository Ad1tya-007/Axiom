import type { NextRequest } from "next/server";
import { buildUpstreamPath, proxyRequest } from "@/lib/proxy-utils";

type RouteParams = {
  params: Promise<{ path: string[] }>;
};

async function handle(request: NextRequest, context: RouteParams): Promise<Response> {
  const { path } = await context.params;
  const upstreamPath = buildUpstreamPath(path);
  if (!upstreamPath) {
    return Response.json(
      { error: { code: "bad_request", message: "Invalid API path." } },
      { status: 400, headers: { "cache-control": "no-store" } },
    );
  }
  return proxyRequest(request, upstreamPath);
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
export const OPTIONS = handle;
export const HEAD = handle;
