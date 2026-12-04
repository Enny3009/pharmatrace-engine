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

export function money(value: string | number | null | undefined, currency = "USD"): string {
  if (value === null || value === undefined) return "-";
  return Number(value).toLocaleString(undefined, { style: "currency", currency });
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

export function humanize(value: string | null | undefined): string {
  if (!value) return "-";
  return value
    .toLowerCase()
    .replace(/[_.]/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
