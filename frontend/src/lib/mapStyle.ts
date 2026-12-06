import { DIVERGING, SEQ_BLUE, SEQ_ORANGE, ZONING_COLORS } from "./palette";
import { fmtMoney, fmtNumber, fmtPct } from "./utils";

export type LayerKey =
  | "existing_zoning"
  | "population_density"
  | "housing_prices"
  | "transit_access"
  | "traffic"
  | "gentrification"
  | "sim_rent_change";

export interface LayerDef {
  key: LayerKey;
  label: string;
  property: string;
  kind: "categorical" | "sequential" | "diverging";
  ramp?: string[];
  simulated: boolean;
  format: (v: number) => string;
  source: string;
}

export const LAYERS: LayerDef[] = [
  { key: "existing_zoning", label: "Existing zoning", property: "dominant_zoning", kind: "categorical", simulated: false, format: String, source: "PLUTO zonedist1 (dominant class by lot area)" },
  { key: "population_density", label: "Population density", property: "pop_density_km2", kind: "sequential", ramp: SEQ_BLUE, simulated: false, format: (v) => `${fmtNumber(v)} /km²`, source: "ACS 2019–2023 B01003 ÷ area (EPSG:32618)" },
  { key: "housing_prices", label: "Housing prices (rent)", property: "rent_map", kind: "sequential", ramp: SEQ_BLUE, simulated: true, format: fmtMoney, source: "ACS median gross rent at start; simulated zone rent in later years" },
  { key: "transit_access", label: "Transit accessibility", property: "access_map", kind: "sequential", ramp: SEQ_BLUE, simulated: false, format: (v) => fmtPct(v, 0), source: "Population within 800 m of a subway station (GTFS)" },
  { key: "traffic", label: "Traffic intensity", property: "congestion", kind: "sequential", ramp: SEQ_ORANGE, simulated: true, format: (v) => v.toFixed(2), source: "Simulated volume / capacity" },
  { key: "gentrification", label: "Gentrification risk", property: "gentrification_risk", kind: "sequential", ramp: SEQ_ORANGE, simulated: true, format: (v) => v.toFixed(2), source: "Estimated risk indicator (simulated)" },
  { key: "sim_rent_change", label: "Simulated rent change", property: "rent_change", kind: "diverging", ramp: DIVERGING, simulated: true, format: (v) => fmtPct(v), source: "Simulated zone rent vs start year" },
];

export function quantileBreaks(values: number[], n: number): number[] {
  const v = values.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (v.length === 0) return [];
  const out: number[] = [];
  for (let i = 1; i < n; i++) out.push(v[Math.min(v.length - 1, Math.floor((i / n) * v.length))]);
  return out.filter((x, i, arr) => i === 0 || x > arr[i - 1]);
}

export function divergingBreaks(values: number[]): number[] {
  const m = Math.max(0.01, ...values.filter(Number.isFinite).map(Math.abs));
  const s = m / 3.5;
  return [-2.5 * s, -1.5 * s, -0.5 * s, 0.5 * s, 1.5 * s, 2.5 * s];
}

/** Build a Mapbox fill-color expression and legend for the active layer. */
export function fillStyle(layer: LayerDef, features: GeoJSON.Feature[]): { color: unknown; legend: { color: string; label: string }[] } {
  const NODATA = "#2a3446";
  if (layer.kind === "categorical") {
    const entries = Object.entries(ZONING_COLORS);
    return {
      color: ["match", ["get", layer.property], ...entries.flat(), NODATA],
      legend: entries.map(([k, c]) => ({ color: c, label: k })),
    };
  }
  const vals = features.map((f) => Number(f.properties?.[layer.property])).filter((x) => Number.isFinite(x));
  const ramp = layer.ramp!;
  const breaks = layer.kind === "diverging" ? divergingBreaks(vals) : quantileBreaks(vals, ramp.length);
  const colors = ramp.slice(0, breaks.length + 1);
  const step: unknown[] = ["step", ["to-number", ["get", layer.property]], colors[0]];
  breaks.forEach((b, i) => step.push(b, colors[i + 1]));
  const legend = colors.map((c, i) => ({
    color: c,
    label: i === 0 ? `< ${layer.format(breaks[0] ?? 0)}` : i === colors.length - 1 ? `≥ ${layer.format(breaks[i - 1])}` : `${layer.format(breaks[i - 1])} – ${layer.format(breaks[i])}`,
  }));
  legend.push({ color: NODATA, label: "no data / non-residential" });
  return { color: ["case", ["==", ["typeof", ["get", layer.property]], "number"], step, NODATA], legend };
}

/** Basemap: Mapbox dark style when a token is configured, otherwise CARTO dark raster tiles (no token needed). */
export function baseStyle(token?: string): string | object {
  if (token) return "mapbox://styles/mapbox/dark-v10";
  // No token: a self-contained dark background (no third-party tile dependency);
  // the NTA polygons, subway lines and stations are the map content.
  return {
    version: 8,
    sources: {},
    layers: [{ id: "background", type: "background", paint: { "background-color": "#0B1120" } }],
  };
}
