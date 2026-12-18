import { type NextRequest, NextResponse } from "next/server";

import { BACKEND_URL, REFRESH_COOKIE, clearSessionCookies, clientForwardHeaders } from "@/lib/server/session";

export const dynamic = "force-dynamic";

/** Revokes the refresh-token family server-side, then drops the cookies. */
export async function POST(request: NextRequest) {
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (refresh) {
    await fetch(`${BACKEND_URL}/api/v1/auth/logout`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...clientForwardHeaders(request.headers) },
      body: JSON.stringify({ refresh_token: refresh }),
      cache: "no-store",
    }).catch(() => undefined);
  }
  const response = NextResponse.json({ ok: true });
  clearSessionCookies(response);
  return response;
}
