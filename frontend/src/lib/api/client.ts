import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "./schema";

/**
 * Typed API client.
 *
 * Types come from the FastAPI OpenAPI document (`npm run gen:api`), so a renamed field or a
 * removed endpoint in the backend becomes a compile error here instead of a runtime bug.
 * Requests go to the same-origin BFF proxy, which attaches the session token server-side.
 */
export const api = createClient<paths>({ baseUrl: "/api/backend" });

export type Schemas = components["schemas"];

/** Normalised error matching the backend envelope {"error": {code, message, details, request_id}}. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
    public requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }

  /** Field-level validation messages, keyed by field name. */
  get fieldErrors(): Record<string, string> {
    const errors = (this.details?.errors as { field: string; message: string }[] | undefined) ?? [];
    return Object.fromEntries(errors.map((e) => [e.field.split(".").pop() ?? e.field, e.message]));
  }
}

interface ErrorBody {
  error?: { code?: string; message?: string; details?: Record<string, unknown>; request_id?: string };
}

export function toApiError(status: number, body: unknown, response?: Response): ApiError {
  const err = (body as ErrorBody | undefined)?.error;
  return new ApiError(
    status,
    err?.code ?? (status === 401 ? "UNAUTHORIZED" : "UNKNOWN_ERROR"),
    err?.message ?? "Unexpected error. Please try again.",
    err?.details ?? {},
    err?.request_id ?? response?.headers.get("x-request-id") ?? undefined,
  );
}

/** Session ended (refresh failed or revoked): send the user back to sign-in. */
const sessionGuard: Middleware = {
  async onResponse({ response }) {
    if (response.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      const body = (await response.clone().json().catch(() => ({}))) as ErrorBody;
      if (body.error?.code === "UNAUTHORIZED") {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.assign(`/login?next=${next}&expired=1`);
      }
    }
    return response;
  },
};
api.use(sessionGuard);

/**
 * Unwraps an openapi-fetch result: returns data or throws a typed ApiError.
 *   const products = await unwrap(api.GET("/api/v1/products", { params: { query } }));
 */
export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await promise;
  if (error !== undefined || !response.ok) throw toApiError(response.status, error, response);
  return data as T;
}

/** Fresh key per user action so network retries are safe (the backend replays the first result). */
export function idempotencyKey(): string {
  return crypto.randomUUID();
}

/** Downloads a binary response (PDF, XLSX, CSV) through the proxy. */
export async function download(path: string, fallbackName: string): Promise<void> {
  const res = await fetch(`/api/backend${path}`);
  if (!res.ok) throw toApiError(res.status, await res.json().catch(() => ({})), res);
  const blob = await res.blob();
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** Opens a PDF in a new tab (certificates). */
export async function openPdf(path: string): Promise<void> {
  const res = await fetch(`/api/backend${path}`);
  if (!res.ok) throw toApiError(res.status, await res.json().catch(() => ({})), res);
  const url = URL.createObjectURL(await res.blob());
  window.open(url, "_blank", "noopener");
}
