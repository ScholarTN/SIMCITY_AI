/** Typed client for the SimCity AI FastAPI backend. */

export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the SimCity AI API. Is the backend running?");
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const details = Array.isArray(body?.details)
      ? body.details.map((d: { loc: string[]; msg: string }) => `${d.loc.slice(1).join(".")}: ${d.msg}`).join("; ")
      : undefined;
    throw new ApiError(res.status, body?.error ?? "error", details || body?.message || res.statusText, body?.details);
  }
  return body as T;
}

export const get = <T,>(p: string) => request<T>(p);
export const post = <T,>(p: string, body: unknown) => request<T>(p, { method: "POST", body: JSON.stringify(body) });
export const del = <T,>(p: string) => request<T>(p, { method: "DELETE" });

// ------------------------------------------------------------------ types
export type JobStatusValue = "queued" | "running" | "paused" | "completed" | "failed" | "cancelled";

export interface JobStatus {
  job_id: string;
  label: string;
  status: JobStatusValue;
  progress: number;
  year: number;
  years: number;
  stage: string;
  created_at: string;
  finished_at?: string | null;
  error?: string | null;
  scenario_id?: string | null;
  n_households: number;
}

export interface SimParams {
  n_households: number;
  years: number;
  seed: number;
  population_growth: number;
  economic_growth: number;
  wage_inflation: number;
  rent_inflation: number;
  rental_price_elasticity: number;
  housing_development_rate: number;
  construction_cost_per_unit: number;
  affordable_share: number;
  relocation_sensitivity: number;
  transportation_investment: number;
  rezoning_buildout_rate: number;
}

export const DEFAULT_PARAMS: SimParams = {
  n_households: 1000,
  years: 5,
  seed: 42,
  population_growth: 0.004,
  economic_growth: 0.02,
  wage_inflation: 0.025,
  rent_inflation: 0.03,
  rental_price_elasticity: 0.6,
  housing_development_rate: 0.012,
  construction_cost_per_unit: 380000,
  affordable_share: 0.2,
  relocation_sensitivity: 1.0,
  transportation_investment: 0.0,
  rezoning_buildout_rate: 0.15,
};

export interface Policy {
  id: string;
  name: string;
  type: string;
  geometry: GeoJSON.Geometry | null;
  zone_ids: string[] | null;
  params: Record<string, number>;
  created_at: string;
  affected_zones?: string[];
}

export interface PolicyTypeSpec {
  label: string;
  params: Record<string, { default: number; min: number; max: number }>;
}

export interface Kpi {
  value: number | null;
  start: number | null;
  end: number | null;
  abs_change: number | null;
  rel_change: number | null;
  unit: string | null;
  label: string;
  type: string;
}

export type YearRow = Record<string, number | null> & { year: number };

export interface Overview {
  meta: { job_id: string; label: string; finished_at?: string };
  year: number;
  kpis: Record<string, Kpi>;
  series: YearRow[];
  observed_history: { rent: { year: number; zori_citywide: number }[]; population: { year: number; population: number }[]; label: string };
  policies_applied: { policy: string; type: string; zones: string[]; effects: Record<string, number> }[];
  agents: Record<string, number>;
  unit_weight: number;
}

export interface Scenario {
  id: string;
  name: string;
  description: string;
  params: SimParams;
  policy_ids: string[];
  job_id: string | null;
  status: JobStatusValue | null;
  created_at: string;
}

export interface CompareResult {
  baseline: { job_id: string; label: string };
  intervention: { job_id: string; label: string };
  years_compared: number;
  identical_starting_conditions: boolean;
  final: Record<string, { baseline: number | null; intervention: number | null; diff: number | null; rel_diff: number | null; label: string; unit: string | null }>;
  series: YearRow[];
  zone_differences: Record<string, number | string | null>[];
  note: string;
}

export interface MetricDef {
  category: string;
  label: string;
  unit: string;
  type: string;
  definition: string;
  method: string;
  limitations: string;
}

export interface DatasetRecord {
  key: string;
  name: string;
  organization: string;
  url: string;
  landing_page: string;
  license: string;
  coverage: string;
  required: boolean;
  purpose: string;
  notes: string;
  download_status: string;
  downloaded_at: string | null;
  bytes: number | null;
  processing_status: string;
  records_raw?: number;
  records_processed?: number;
  missing_values?: Record<string, number>;
  missing_note?: string;
  status_note?: string;
  detail?: string;
}

export interface Provenance {
  generated_at: string;
  zones: number;
  residential_zones: number;
  datasets: DatasetRecord[];
  imputation: { median_income_imputed_zones: number; median_rent_imputed_zones: number; method: string };
  derived_indicators: { name: string; type: string; method: string }[];
}

export type ZoneMetricRow = Record<string, number | string | null> & { zone_id: string };
