import { type NextRequest, NextResponse } from "next/server";

import { backendPath } from "@/lib/proxy-path";
import {
  ACCESS_COOKIE,
  BACKEND_URL,
  REFRESH_COOKIE,
  type TokenPair,
  clearSessionCookies,
  clientForwardHeaders,
  refreshSession,
  setSessionCookies,
} from "@/lib/server/session";

/**
 * BFF proxy: /api/backend/api/v1/<anything>  ->  BACKEND_URL/api/v1/<anything>
 *
 * - attaches the bearer token from the httpOnly cookie (the browser never holds it)
 * - refreshes transparently when the access token expired, then retries once
 * - only forwards the public API surface (/api/v1/*); /metrics etc. stay internal
 */

export const dynamic = "force-dynamic";

const FORWARD_REQUEST_HEADERS = ["content-type", "accept", "idempotency-key"];
const FORWARD_RESPONSE_HEADERS = [
  "content-type",
  "content-disposition",
  "x-request-id",
  "idempotent-replayed",
  "x-ratelimit-limit",
  "x-ratelimit-remaining",
  "x-ratelimit-reset",
  "retry-after",
];

async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const joined = backendPath(path);
  if (!joined) {
    return NextResponse.json({ error: { code: "NOT_FOUND", message: "Unknown API path." } }, { status: 404 });
  }

  const target = `${BACKEND_URL}/${joined}${request.nextUrl.search}`;
  const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
  const base: Record<string, string> = clientForwardHeaders(request.headers);
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) base[name] = value;
  }

  let access = request.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  let renewed: TokenPair | null = null;
  let sessionEnded = false;

  // Access cookie already expired (it is set to die just before the JWT): refresh up front.
  if (!access && refresh) {
    renewed = await refreshSession(refresh, base);
    access = renewed?.access_token;
    sessionEnded = !renewed;
  }

  const send = (token: string | undefined) =>
    fetch(target, {
      method: request.method,
      headers: token ? { ...base, Authorization: `Bearer ${token}` } : base,
      body,
      cache: "no-store",
      redirect: "manual",
    });

  let upstream = await send(access);

  // Token rejected (e.g. revoked by password change elsewhere): one refresh attempt, then retry.
  if (upstream.status === 401 && refresh && !renewed) {
    const code = await upstream
      .clone()
      .json()
      .then((b) => b?.error?.code as string | undefined)
      .catch(() => undefined);
    if (code === "UNAUTHORIZED") {
      renewed = await refreshSession(refresh, base);
      if (renewed) upstream = await send(renewed.access_token);
      else sessionEnded = true;
    }
  }

  const headers = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  const response = new NextResponse(upstream.body, { status: upstream.status, headers });

  if (renewed) setSessionCookies(response, renewed);
  // The session was ended server-side (deactivated, role changed, signed out everywhere, password
  // changed): drop the cookies, or the route guard would keep treating the browser as signed in
  // and bounce it between /login and /dashboard.
  else if (sessionEnded) clearSessionCookies(response);
  return response;
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
