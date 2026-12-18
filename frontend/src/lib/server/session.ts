import "server-only";

import type { NextResponse } from "next/server";

/**
 * Server-side session handling for the Backend-for-Frontend (BFF).
 *
 * The browser never sees a JWT: access and refresh tokens live in httpOnly, SameSite=Lax cookies
 * that only this Next.js server reads. Client code talks to `/api/backend/*`, and the proxy
 * attaches the bearer token server-side.
 */

export const ACCESS_COOKIE = "pt_access";
export const REFRESH_COOKIE = "pt_refresh";
export const BACKEND_URL = (process.env.BACKEND_URL ?? "http://localhost:8000").replace(/\/$/, "");
const SECURE = process.env.COOKIE_SECURE === "true";
const REFRESH_MAX_AGE = 7 * 24 * 60 * 60;

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

export function setSessionCookies(response: NextResponse, tokens: TokenPair): void {
  const base = { httpOnly: true, sameSite: "lax" as const, secure: SECURE, path: "/" };
  // Expire the access cookie slightly before the JWT so the proxy refreshes proactively.
  response.cookies.set(ACCESS_COOKIE, tokens.access_token, { ...base, maxAge: Math.max(tokens.expires_in - 30, 30) });
  response.cookies.set(REFRESH_COOKIE, tokens.refresh_token, { ...base, maxAge: REFRESH_MAX_AGE });
}

export function clearSessionCookies(response: NextResponse): void {
  response.cookies.set(ACCESS_COOKIE, "", { path: "/", maxAge: 0 });
  response.cookies.set(REFRESH_COOKIE, "", { path: "/", maxAge: 0 });
}

/**
 * Refresh tokens are single-use (the backend rotates them and treats reuse as theft).
 * When several browser requests race with an expired access token, they must share ONE
 * refresh call, otherwise the second call would present an already-rotated token and the
 * backend would revoke the whole session. Results are cached briefly for late arrivals that
 * still carry the old cookie.
 */
const inflight = new Map<string, { promise: Promise<TokenPair | null>; expires: number }>();

export async function refreshSession(refreshToken: string, forwardHeaders: HeadersInit): Promise<TokenPair | null> {
  const now = Date.now();
  for (const [key, entry] of inflight) if (entry.expires < now) inflight.delete(key);

  const cached = inflight.get(refreshToken);
  if (cached) return cached.promise;

  const promise = (async () => {
    const res = await fetch(`${BACKEND_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...forwardHeaders },
      body: JSON.stringify({ refresh_token: refreshToken }),
      cache: "no-store",
    });
    return res.ok ? ((await res.json()) as TokenPair) : null;
  })();
  inflight.set(refreshToken, { promise, expires: now + 15_000 });
  return promise;
}

/** Headers that let the backend see the real client (rate limits, audit-trail IP / user agent). */
export function clientForwardHeaders(incoming: Headers): Record<string, string> {
  const out: Record<string, string> = {};
  const forwarded = incoming.get("x-forwarded-for") ?? incoming.get("x-real-ip");
  if (forwarded) out["X-Forwarded-For"] = forwarded;
  const ua = incoming.get("user-agent");
  if (ua) out["User-Agent"] = ua;
  const requestId = incoming.get("x-request-id");
  if (requestId) out["X-Request-ID"] = requestId;
  return out;
}
