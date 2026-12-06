/** Validated dark-mode palette (dataviz reference palette, validated on card surface #151F30:
 * lightness band, chroma floor, CVD ΔE ≥ 11.1, normal-vision ΔE ≥ 21.1, contrast ≥ 3:1). */
export const SERIES = {
  blue: "#338ced",
  orange: "#e76624",
  aqua: "#00a888",
  yellow: "#d28e05",
  magenta: "#e24d8b",
  green: "#0aac23",
  violet: "#9887ef",
};
export const CATEGORICAL = [SERIES.blue, SERIES.orange, SERIES.aqua, SERIES.yellow, SERIES.magenta];

/** Roles: baseline vs intervention, simulated vs observed. */
export const ROLE = { baseline: SERIES.blue, intervention: SERIES.orange, simulated: SERIES.blue, observed: SERIES.aqua };

/** Sequential single-hue ramps for choropleths on a dark basemap: low recedes (dark) → high (light). */
export const SEQ_BLUE = ["#0e3d7e", "#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#cce3fd"];
export const SEQ_ORANGE = ["#5b2208", "#80310c", "#a94313", "#e76624", "#f0905e", "#f6b896", "#fbdcc9"];
/** Diverging blue ↔ red with neutral gray midpoint. */
export const DIVERGING = ["#1757ac", "#338ced", "#9dc8f7", "#383838", "#f4a3a3", "#eb6263", "#b52a2b"];

export const ZONING_COLORS: Record<string, string> = {
  residential: SERIES.blue,
  commercial: SERIES.orange,
  manufacturing: SERIES.magenta,
  park: SERIES.green,
  special: SERIES.violet,
  unknown: "#64748b",
};

export const GRID = "#24324A";
export const AXIS = "#94A3B8";
