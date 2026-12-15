import { type ClassValue, clsx } from "clsx";
import { format, formatDistanceToNow, parseISO } from "date-fns";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/** Decimal values arrive from the API as strings ("120.0000"); render them without noise. */
export function qty(value: string | number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return "-";
  const n = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(n)) return String(value);
  return n.toLocaleString(undefined, { maximumFractionDigits: digits });
}

/** Currencies offered when raising a purchase order (ISO 4217). */
export const CURRENCIES: [string, string][] = [
  ["USD", "US dollar"],
  ["EUR", "Euro"],
  ["GBP", "British pound"],
  ["CHF", "Swiss franc"],
  ["CAD", "Canadian dollar"],
  ["AUD", "Australian dollar"],
  ["JPY", "Japanese yen"],
  ["INR", "Indian rupee"],
  ["NGN", "Nigerian naira"],
  ["ZAR", "South African rand"],
];

export function money(value: string | number | null | undefined, currency = "USD"): string {
  if (value === null || value === undefined) return "-";
  try {
    return Number(value).toLocaleString(undefined, { style: "currency", currency });
  } catch {
    // Not a currency code the browser knows (for example a stored legacy value): never crash the page.
    return `${Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`.trim();
  }
}

export function date(value: string | null | undefined): string {
  if (!value) return "-";
  return format(parseISO(value), "dd MMM yyyy");
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return "-";
  return format(parseISO(value), "dd MMM yyyy, HH:mm");
}

export function ago(value: string | null | undefined): string {
  if (!value) return "-";
  return formatDistanceToNow(parseISO(value), { addSuffix: true });
}

export function daysUntil(isoDate: string): number {
  const ms = parseISO(isoDate).getTime() - new Date().setHours(0, 0, 0, 0);
  return Math.round(ms / 86_400_000);
}

export function shortId(id: string | null | undefined): string {
  return id ? id.slice(0, 8) : "-";
}

/** Codes whose readable form isn't just the words of the code. */
const LABELS: Record<string, string> = {
  // temperature zones / storage types
  AMBIENT_15_25C: "Ambient (15–25 °C)",
  REFRIGERATED_2_8C: "Refrigerated (2–8 °C)",
  FROZEN_MINUS_20C: "Frozen (−20 °C)",
  ULTRA_LOW_MINUS_80C: "Ultra-low (−80 °C)",
  CRYO_LN2: "Cryogenic (liquid nitrogen)",
  // signature meanings and other codes with abbreviations
  QC_APPROVED: "QC approved",
  QA_OFFICER: "QA officer",
  PREFILLED_SYRINGE: "Pre-filled syringe",
  PURCHASE_ORDER: "Purchase order",
  GOODS_RECEIPT: "Goods receipt",
  IN_TRANSIT: "In transit",
  DEAD_LETTER: "Failed (dead letter)",
  CAPA: "CAPA",
  SOP: "SOP",
  GMP: "GMP",
  GDP: "GDP",
};

/** Words that stay in capitals inside an otherwise sentence-case label. */
const ACRONYMS = new Set([
  "po",
  "sku",
  "qa",
  "qc",
  "api",
  "id",
  "csv",
  "pdf",
  "xlsx",
  "coa",
  "fefo",
  "gmp",
  "gdp",
  "capa",
  "sop",
  "ln2",
  "iot",
]);

/**
 * Readable sentence-case label for an API code: PARTIALLY_RECEIVED → "Partially received",
 * REFRIGERATED_2_8C → "Refrigerated (2–8 °C)", PO_RECEIVED → "PO received".
 */
export function label(value: string | null | undefined): string {
  if (!value) return "-";
  const known = LABELS[value];
  if (known) return known;
  const words = value
    .replace(/[_.]+/g, " ")
    .trim()
    .split(/\s+/)
    .map((w, i) => {
      const lower = w.toLowerCase();
      if (ACRONYMS.has(lower)) return lower.toUpperCase();
      return i === 0 ? lower.charAt(0).toUpperCase() + lower.slice(1) : lower;
    });
  return words.join(" ");
}

/** @deprecated name kept so existing screens keep working; same as {@link label}. */
export const humanize = label;

/** Public address of the PharmaTrace API, for copy-paste examples shown to integrators. */
export const PUBLIC_API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
