import { type NextRequest, NextResponse } from "next/server";

import { BACKEND_URL, type TokenPair, clientForwardHeaders, setSessionCookies } from "@/lib/server/session";

export const dynamic = "force-dynamic";

/** Exchanges credentials for tokens and stores them in httpOnly cookies. Returns no token to JS. */
export async function POST(request: NextRequest) {
  const upstream = await fetch(`${BACKEND_URL}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...clientForwardHeaders(request.headers) },
    body: await request.text(),
    cache: "no-store",
  });

  if (!upstream.ok) {
    const payload = await upstream.json().catch(() => ({ error: { code: "LOGIN_FAILED", message: "Sign-in failed." } }));
    const res = NextResponse.json(payload, { status: upstream.status });
    const retry = upstream.headers.get("retry-after");
    if (retry) res.headers.set("retry-after", retry);
    return res;
  }

  const tokens = (await upstream.json()) as TokenPair;
  const response = NextResponse.json({ ok: true });
  setSessionCookies(response, tokens);
  return response;
}
