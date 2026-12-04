import { ApiError, toApiError, unwrap } from "./client";

function response(status: number, headers: Record<string, string> = {}) {
  return new Response(null, { status, headers });
}

describe("toApiError", () => {
  it("maps the backend error envelope", () => {
    const err = toApiError(409, {
      error: { code: "CONCURRENCY_CONFLICT", message: "Record changed", details: { expected: 3 }, request_id: "req-1" },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.code).toBe("CONCURRENCY_CONFLICT");
    expect(err.message).toBe("Record changed");
    expect(err.details).toEqual({ expected: 3 });
    expect(err.requestId).toBe("req-1");
  });

  it("falls back for non-envelope bodies and uses the response request id", () => {
    const err = toApiError(502, "Bad gateway", response(502, { "x-request-id": "req-2" }));
    expect(err.code).toBe("UNKNOWN_ERROR");
    expect(err.message).toMatch(/unexpected error/i);
    expect(err.requestId).toBe("req-2");
  });

  it("treats a bare 401 as UNAUTHORIZED", () => {
    expect(toApiError(401, {}).code).toBe("UNAUTHORIZED");
  });
});

describe("ApiError.fieldErrors", () => {
  it("keys validation messages by the last path segment", () => {
    const err = new ApiError(422, "VALIDATION_ERROR", "Invalid input", {
      errors: [
        { field: "body.new_password", message: "Too short" },
        { field: "email", message: "Invalid email" },
      ],
    });
    expect(err.fieldErrors).toEqual({ new_password: "Too short", email: "Invalid email" });
  });

  it("is empty when there are no field errors", () => {
    expect(new ApiError(400, "BAD", "x").fieldErrors).toEqual({});
  });
});

describe("unwrap", () => {
  it("returns data on success", async () => {
    await expect(unwrap(Promise.resolve({ data: { id: 1 }, response: response(200) }))).resolves.toEqual({ id: 1 });
  });

  it("throws a typed ApiError on failure", async () => {
    const failing = unwrap(
      Promise.resolve({
        error: { error: { code: "SEPARATION_OF_DUTIES", message: "Another person must approve" } },
        response: response(403),
      }),
    );
    await expect(failing).rejects.toMatchObject({ status: 403, code: "SEPARATION_OF_DUTIES" });
  });
});
