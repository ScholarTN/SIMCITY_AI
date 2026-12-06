import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Simulation year 0 corresponds to the ACS 2019–2023 5-year vintage (reference year 2023). */
export const BASE_YEAR = 2023;

export function fmtNumber(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(1)}k`;
  return v.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function fmtMoney(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return Math.abs(v) >= 1e5 ? `$${fmtNumber(v)}` : `$${Math.round(v).toLocaleString("en-US")}`;
}

export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtSigned(v: number | null | undefined, f: (x: number) => string = (x) => fmtNumber(x, 2)): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${f(Math.abs(v))}`;
}

/** Format a metric according to its unit string from the API catalogue. */
export function fmtByUnit(v: number | null | undefined, unit?: string | null): string {
  if (!unit) return fmtNumber(v, 2);
  if (unit.startsWith("USD")) return fmtMoney(v);
  if (unit.startsWith("share")) return fmtPct(v);
  if (unit.includes("index") || unit.includes("volume / capacity")) return fmtNumber(v, 3);
  if (unit === "minutes" || unit === "km") return fmtNumber(v, 1);
  return fmtNumber(v, 0);
}
