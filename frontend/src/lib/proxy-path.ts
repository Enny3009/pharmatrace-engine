/**
 * Validates the catch-all segments of the BFF proxy and rebuilds a safe upstream path.
 *
 * Only the public API surface (`api/v1/...`) may be reached. Dot segments and segments that
 * smuggle a separator (for example a decoded `%2e%2e` or `%2f`) are rejected so a request
 * can never be normalised onto an internal route such as `/metrics` or `/docs`.
 * Each segment is re-encoded because Next.js hands them to us already decoded.
 */
export function backendPath(segments: readonly string[]): string | null {
  if (segments.length < 3 || segments[0] !== "api" || segments[1] !== "v1") return null;
  for (const s of segments) {
    if (s === "" || s === "." || s === ".." || /[/\\]/.test(s)) return null;
  }
  return segments.map(encodeURIComponent).join("/");
}
