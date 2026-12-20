import type { NextRequest } from "next/server";
import { proxyRequest } from "@/lib/proxy-utils";

export async function GET(request: NextRequest): Promise<Response> {
  return proxyRequest(request, "/health");
}

export async function HEAD(request: NextRequest): Promise<Response> {
  return proxyRequest(request, "/health");
}
