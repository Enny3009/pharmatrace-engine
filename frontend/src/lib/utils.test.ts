import { addDays, format } from "date-fns";

import { cn, daysUntil, humanize, label, money, qty, shortId } from "./utils";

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

describe("label", () => {
  it("turns enum and dotted names into sentence-case labels", () => {
    expect(label("PENDING_APPROVAL")).toBe("Pending approval");
    expect(label("batch.released")).toBe("Batch released");
    expect(label(null)).toBe("-");
  });

  it("keeps acronyms and reads temperature zones naturally", () => {
    expect(label("PO_RECEIVED")).toBe("PO received");
    expect(label("REFRIGERATED_2_8C")).toBe("Refrigerated (2–8 °C)");
    expect(label("FROZEN_MINUS_20C")).toBe("Frozen (−20 °C)");
    expect(humanize("QC_APPROVED")).toBe("QC approved");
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

describe("money", () => {
  it("never throws on a code the browser does not know", () => {
    expect(() => money(12.5, "G")).not.toThrow();
    expect(money(12.5, "G")).toContain("12.50");
  });
  it("formats known currencies", () => {
    expect(money(12.5, "GBP")).toContain("12.50");
  });
});
