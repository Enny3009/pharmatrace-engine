import { addDays, format } from "date-fns";

import { cn, daysUntil, humanize, qty, shortId } from "./utils";

describe("qty", () => {
  it("renders API decimal strings without trailing noise", () => {
    expect(qty("120.0000")).toBe((120).toLocaleString());
    expect(qty("12.3456", 2)).toBe((12.35).toLocaleString());
  });

  it("handles empty and non-numeric values", () => {
    expect(qty(null)).toBe("-");
    expect(qty(undefined)).toBe("-");
    expect(qty("")).toBe("-");
    expect(qty("n/a")).toBe("n/a");
    expect(qty(0)).toBe("0");
  });
});

describe("humanize", () => {
  it("turns enum and dotted names into labels", () => {
    expect(humanize("PENDING_APPROVAL")).toBe("Pending Approval");
    expect(humanize("batch.released")).toBe("Batch Released");
    expect(humanize(null)).toBe("-");
  });
});

describe("daysUntil", () => {
  it("counts whole days from today", () => {
    expect(daysUntil(format(new Date(), "yyyy-MM-dd"))).toBe(0);
    expect(daysUntil(format(addDays(new Date(), 30), "yyyy-MM-dd"))).toBe(30);
    expect(daysUntil(format(addDays(new Date(), -2), "yyyy-MM-dd"))).toBe(-2);
  });
});

describe("misc", () => {
  it("shortId keeps the first 8 characters", () => {
    expect(shortId("3f1c9a52-0000-4000-8000-000000000001")).toBe("3f1c9a52");
    expect(shortId(null)).toBe("-");
  });

  it("cn merges conflicting Tailwind classes", () => {
    expect(cn("px-2", "px-4", false && "hidden")).toBe("px-4");
  });
});
