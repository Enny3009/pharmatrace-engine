import { backendPath } from "./proxy-path";

describe("backendPath", () => {
  it("allows the public API surface", () => {
    expect(backendPath(["api", "v1", "products"])).toBe("api/v1/products");
    expect(backendPath(["api", "v1", "batches", "3f1c9a52-0000-4000-8000-000000000001", "release"])).toBe(
      "api/v1/batches/3f1c9a52-0000-4000-8000-000000000001/release",
    );
  });

  it("rejects anything outside /api/v1", () => {
    expect(backendPath(["metrics"])).toBeNull();
    expect(backendPath(["docs"])).toBeNull();
    expect(backendPath(["api", "v2", "products"])).toBeNull();
    expect(backendPath(["api", "v1"])).toBeNull();
  });

  it("rejects dot segments and smuggled separators", () => {
    expect(backendPath(["api", "v1", "..", "..", "metrics"])).toBeNull();
    expect(backendPath(["api", "v1", "."])).toBeNull();
    expect(backendPath(["api", "v1", "a/../../metrics"])).toBeNull();
    expect(backendPath(["api", "v1", "a\\b"])).toBeNull();
    expect(backendPath(["api", "v1", ""])).toBeNull();
  });

  it("re-encodes decoded segments", () => {
    expect(backendPath(["api", "v1", "audit-ledger", "entity", "BATCH", "a b"])).toBe("api/v1/audit-ledger/entity/BATCH/a%20b");
    expect(backendPath(["api", "v1", "x?admin=1"])).toBe("api/v1/x%3Fadmin%3D1");
  });
});
