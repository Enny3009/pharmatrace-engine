import { type NextRequest, NextResponse } from "next/server";

/**
 * Route guard. A session exists when the httpOnly refresh cookie is present; the access cookie
 * may already have expired - the API proxy renews it on the next request.
 */
const PUBLIC_PATHS = ["/login", "/register", "/forgot-password", "/reset-password"];

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  // Sent here because the session ended: forget the cookies so the guard does not bounce back.
  if (pathname === "/login" && request.nextUrl.searchParams.get("expired") === "1") {
    const response = NextResponse.next();
    response.cookies.set("pt_access", "", { path: "/", maxAge: 0 });
    response.cookies.set("pt_refresh", "", { path: "/", maxAge: 0 });
    return response;
  }
  const hasSession = Boolean(request.cookies.get("pt_refresh")?.value);
  const isPublic = PUBLIC_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));

  if (!hasSession && !isPublic) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = pathname === "/" ? "" : `?next=${encodeURIComponent(pathname + search)}`;
    return NextResponse.redirect(url);
  }
  if (hasSession && (isPublic || pathname === "/")) {
    const url = request.nextUrl.clone();
    url.pathname = "/dashboard";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  // Everything except API routes, Next internals and static files.
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|icon.svg|.*\\.(?:png|svg|jpg|ico)$).*)"],
};
