import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import mapboxgl from "mapbox-gl";
import MapboxDraw from "@mapbox/mapbox-gl-draw";
import "mapbox-gl/dist/mapbox-gl.css";
import "@mapbox/mapbox-gl-draw/dist/mapbox-gl-draw.css";
import { Eye, Layers, MousePointerClick, Pencil, Play, Save, Trash2, X } from "lucide-react";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Select, Slider, Switch } from "@/components/ui";
import { ErrorState, Loading } from "@/components/common";
import { ApiError, del, post, type Policy, type PolicyTypeSpec, type ZoneMetricRow } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useApp } from "@/lib/store";
import { LAYERS, baseStyle, fillStyle, type LayerKey } from "@/lib/mapStyle";
import { BASE_YEAR, cn, fmtMoney, fmtNumber, fmtPct } from "@/lib/utils";

const TOKEN = import.meta.env.VITE_MAPBOX_TOKEN as string | undefined;
const NYC_CENTER: [number, number] = [-73.94, 40.71];

type FC = GeoJSON.FeatureCollection;

export default function CityMap() {
  const navigate = useNavigate();
  const { resultsJobId, selectedPolicyIds, togglePolicy, completedTick } = useApp();
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const drawRef = useRef<MapboxDraw | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [mapError, setMapError] = useState<string | null>(null);

  const zones = useApi<FC>("/api/geospatial/zones");
  const stations = useApi<FC>("/api/geospatial/layers/stations");
  const lines = useApi<FC>("/api/geospatial/layers/subway_lines");
  const types = useApi<{ types: Record<string, PolicyTypeSpec> }>("/api/policies/types");
  const policies = useApi<Policy[]>("/api/policies");

  const [layerKey, setLayerKey] = useState<LayerKey>("existing_zoning");
  const [year, setYear] = useState<number | null>(null);
  const metrics = useApi<{ year: number; zones: ZoneMetricRow[] }>(
    resultsJobId ? `/api/geospatial/zone-metrics?job_id=${resultsJobId}${year !== null ? `&year=${year}` : ""}&t=${completedTick}` : null,
  );
  const startMetrics = useApi<{ year: number; zones: ZoneMetricRow[] }>(resultsJobId ? `/api/geospatial/zone-metrics?job_id=${resultsJobId}&year=0` : null);
  const [showStations, setShowStations] = useState(true);
  const [showLines, setShowLines] = useState(true);
  const [showPolicies, setShowPolicies] = useState(true);

  const [selectedZones, setSelectedZones] = useState<string[]>([]);
  const [inspect, setInspect] = useState<Record<string, unknown> | null>(null);
  const [drawn, setDrawn] = useState<GeoJSON.Feature | null>(null);

  // intervention editor
  const [ptype, setPtype] = useState("industrial_to_residential");
  const [pname, setPname] = useState("");
  const [pparams, setPparams] = useState<Record<string, number>>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  const [saveOk, setSaveOk] = useState<string | null>(null);

  const spec = types.data?.types[ptype];
  useEffect(() => {
    if (spec) setPparams(Object.fromEntries(Object.entries(spec.params).map(([k, v]) => [k, v.default])));
  }, [ptype, spec]);

  const layer = LAYERS.find((l) => l.key === layerKey)!;
  const maxYear = metrics.data ? Math.max(metrics.data.year, year ?? 0) : 0;

  // merge observed zone attributes with simulated metrics for the chosen year
  const merged = useMemo<FC | null>(() => {
    if (!zones.data) return null;
    const m = new Map((metrics.data?.zones ?? []).map((r) => [r.zone_id, r]));
    const s0 = new Map((startMetrics.data?.zones ?? []).map((r) => [r.zone_id, r]));
    return {
      type: "FeatureCollection",
      features: zones.data.features.map((f) => {
        const p = f.properties ?? {};
        const sim = m.get(p.zone_id as string);
        const st = s0.get(p.zone_id as string);
        const rentSim = sim?.rent as number | null | undefined;
        const rentStart = st?.rent as number | null | undefined;
        return {
          ...f,
          id: undefined,
          properties: {
            ...p,
            ...(sim ?? {}),
            selected: selectedZones.includes(p.zone_id as string),
            rent_map: rentSim ?? (p.residential ? p.median_rent : null),
            access_map: sim ? sim.pct_near_station : p.pct_pop_near_station,
            rent_change: rentSim && rentStart ? rentSim / rentStart - 1 : null,
          },
        };
      }),
    };
  }, [zones.data, metrics.data, startMetrics.data, selectedZones]);

  const style = useMemo(() => (merged ? fillStyle(layer, merged.features) : null), [merged, layer]);

  const policyFC = useMemo<FC>(() => {
    const feats: GeoJSON.Feature[] = [];
    (policies.data ?? []).forEach((p) => {
      if (p.geometry) feats.push({ type: "Feature", geometry: p.geometry, properties: { id: p.id, name: p.name, type: p.type, selected: selectedPolicyIds.includes(p.id) } });
      else if (p.zone_ids && zones.data) {
        zones.data.features
          .filter((f) => p.zone_ids!.includes(f.properties?.zone_id))
          .forEach((f) => feats.push({ type: "Feature", geometry: f.geometry, properties: { id: p.id, name: p.name, type: p.type, selected: selectedPolicyIds.includes(p.id) } }));
      }
    });
    return { type: "FeatureCollection", features: feats };
  }, [policies.data, zones.data, selectedPolicyIds]);

  // ------------------------------------------------------------- map initialisation
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    try {
      mapboxgl.accessToken = TOKEN ?? "";
      const map = new mapboxgl.Map({
        container: containerRef.current,
        style: baseStyle(TOKEN) as mapboxgl.Style,
        center: NYC_CENTER,
        zoom: 10.1,
        minZoom: 9,
        maxBounds: [[-74.6, 40.35], [-73.3, 41.1]],
        attributionControl: true,
        preserveDrawingBuffer: true,
      });
      map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-left");
      map.addControl(new mapboxgl.ScaleControl({ unit: "metric" }), "bottom-left");
      const draw = new MapboxDraw({
        displayControlsDefault: false,
        controls: { polygon: true, line_string: true, point: true, trash: true },
      });
      map.addControl(draw as unknown as mapboxgl.IControl, "top-left");
      drawRef.current = draw;
      const onDraw = () => {
        const all = draw.getAll();
        const last = all.features[all.features.length - 1] ?? null;
        // keep a single active sketch
        if (all.features.length > 1) all.features.slice(0, -1).forEach((f) => draw.delete(String(f.id)));
        setDrawn(last);
      };
      map.on("draw.create", onDraw);
      map.on("draw.update", onDraw);
      map.on("draw.delete", () => setDrawn(null));
      map.on("load", () => setMapReady(true));
      map.on("error", (e) => {
        // tile errors are non-fatal; record the first one for the user
        if (e?.error?.message && !String(e.error.message).includes("tile")) setMapError(String(e.error.message));
      });
      mapRef.current = map;
    } catch (e) {
      setMapError(e instanceof Error ? e.message : "Map failed to initialise (WebGL unavailable?)");
    }
    return () => {
      mapRef.current?.remove();
      mapRef.current = null;
    };
  }, []);

  // ------------------------------------------------------------- data layers
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !merged || !style) return;
    const src = map.getSource("zones") as mapboxgl.GeoJSONSource | undefined;
    if (src) src.setData(merged);
    else {
      map.addSource("zones", { type: "geojson", data: merged });
      map.addLayer({ id: "zones-fill", type: "fill", source: "zones", paint: { "fill-color": style.color as mapboxgl.Expression, "fill-opacity": 0.72 } });
      map.addLayer({ id: "zones-line", type: "line", source: "zones", paint: { "line-color": "#0B1120", "line-width": 0.6 } });
      map.addLayer({
        id: "zones-selected",
        type: "line",
        source: "zones",
        filter: ["==", ["get", "selected"], true],
        paint: { "line-color": "#06B6D4", "line-width": 2.5 },
      });
      map.on("click", "zones-fill", (e) => {
        const f = e.features?.[0];
        if (!f) return;
        const mode = drawRef.current?.getMode();
        if (mode && mode !== "simple_select") return;
        setInspect(f.properties as Record<string, unknown>);
      });
      map.on("mouseenter", "zones-fill", () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", "zones-fill", () => (map.getCanvas().style.cursor = ""));
    }
    map.setPaintProperty("zones-fill", "fill-color", style.color as mapboxgl.Expression);
  }, [mapReady, merged, style]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !lines.data) return;
    if (!map.getSource("lines")) {
      map.addSource("lines", { type: "geojson", data: lines.data });
      map.addLayer({ id: "subway-lines", type: "line", source: "lines", paint: { "line-color": ["get", "route_color"], "line-width": 1.6, "line-opacity": 0.9 } });
    }
    map.setLayoutProperty("subway-lines", "visibility", showLines ? "visible" : "none");
  }, [mapReady, lines.data, showLines]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !stations.data) return;
    if (!map.getSource("stations")) {
      map.addSource("stations", { type: "geojson", data: stations.data });
      map.addLayer({
        id: "stations",
        type: "circle",
        source: "stations",
        paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 1.5, 14, 5], "circle-color": "#F8FAFC", "circle-stroke-color": "#0B1120", "circle-stroke-width": 1 },
      });
      const popup = new mapboxgl.Popup({ closeButton: false, closeOnClick: false });
      map.on("mouseenter", "stations", (e) => {
        const p = e.features?.[0]?.properties;
        if (!p) return;
        popup
          .setLngLat(e.lngLat)
          .setHTML(`<b>${String(p.stop_name).replace(/[<>&]/g, "")}</b><br/>${String(p.routes ?? "").replace(/[<>&]/g, "")} · ${fmtNumber(Number(p.weekday_departures))} weekday departures`)
          .addTo(map);
      });
      map.on("mouseleave", "stations", () => popup.remove());
    }
    map.setLayoutProperty("stations", "visibility", showStations ? "visible" : "none");
  }, [mapReady, stations.data, showStations]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("policies") as mapboxgl.GeoJSONSource | undefined;
    if (src) src.setData(policyFC);
    else {
      map.addSource("policies", { type: "geojson", data: policyFC });
      map.addLayer({
        id: "policies-fill",
        type: "fill",
        source: "policies",
        filter: ["!=", ["geometry-type"], "LineString"],
        paint: { "fill-color": "#06B6D4", "fill-opacity": ["case", ["get", "selected"], 0.28, 0.1] },
      });
      map.addLayer({
        id: "policies-line",
        type: "line",
        source: "policies",
        paint: { "line-color": "#06B6D4", "line-width": ["case", ["get", "selected"], 3, 1.5], "line-dasharray": [2, 1.5] },
      });
    }
    ["policies-fill", "policies-line"].forEach((id) => map.setLayoutProperty(id, "visibility", showPolicies ? "visible" : "none"));
  }, [mapReady, policyFC, showPolicies]);

  // ------------------------------------------------------------- actions
  const toggleZone = useCallback((zid: string) => setSelectedZones((z) => (z.includes(zid) ? z.filter((x) => x !== zid) : [...z, zid])), []);

  const geometryOk = (() => {
    if (!drawn) return false;
    const t = drawn.geometry.type;
    if (t === "Polygon") return true;
    if (t === "LineString") return ptype === "transit_corridor";
    if (t === "Point") return ptype === "transit_station";
    return false;
  })();
  const canSave = !!pname.trim() && (geometryOk || selectedZones.length > 0) && !saving;

  async function savePolicy() {
    setSaving(true);
    setSaveError(null);
    setSaveOk(null);
    try {
      const body = {
        name: pname.trim(),
        type: ptype,
        params: pparams,
        ...(geometryOk && drawn ? { geometry: drawn.geometry } : { zone_ids: selectedZones }),
      };
      const p = await post<Policy>("/api/policies", body);
      setSaveOk(`Saved “${p.name}” — affects ${p.affected_zones?.length ?? 0} zone(s): ${(p.affected_zones ?? []).slice(0, 6).join(", ")}${(p.affected_zones?.length ?? 0) > 6 ? "…" : ""}`);
      togglePolicy(p.id);
      drawRef.current?.deleteAll();
      setDrawn(null);
      setSelectedZones([]);
      setPname("");
      policies.reload();
    } catch (e) {
      setSaveError(e as ApiError);
    } finally {
      setSaving(false);
    }
  }

  async function deletePolicy(id: string) {
    try {
      await del(`/api/policies/${id}`);
      if (selectedPolicyIds.includes(id)) togglePolicy(id);
      policies.reload();
    } catch (e) {
      setSaveError(e as ApiError);
    }
  }

  function zoomToPolicy(p: Policy) {
    const map = mapRef.current;
    if (!map) return;
    const feats = policyFC.features.filter((f) => f.properties?.id === p.id);
    const coords: number[][] = [];
    const walk = (c: unknown): void => {
      if (Array.isArray(c) && typeof c[0] === "number") coords.push(c as number[]);
      else if (Array.isArray(c)) c.forEach(walk);
    };
    feats.forEach((f) => walk((f.geometry as GeoJSON.Polygon).coordinates));
    if (!coords.length) return;
    const xs = coords.map((c) => c[0]);
    const ys = coords.map((c) => c[1]);
    map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: 80, maxZoom: 14 });
  }

  const loadingAny = zones.loading || types.loading;

  return (
    <div className="-m-4 flex h-[calc(100vh-3rem)] flex-col md:-m-6 lg:flex-row">
      {/* map */}
      <div className="relative min-h-[420px] flex-1">
        <div ref={containerRef} style={{ position: "absolute", top: 0, right: 0, bottom: 0, left: 0 }} data-testid="map-container" />
        {(loadingAny || !mapReady) && !mapError && (
          <div className="absolute inset-0 flex items-center justify-center bg-bg/40">
            <Loading label="Loading NYC geography…" />
          </div>
        )}
        {mapError && (
          <div className="absolute left-4 right-4 top-16">
            <ErrorState error={new Error(mapError)} />
          </div>
        )}
        <ErrorState error={zones.error} onRetry={zones.reload} className="absolute left-14 right-4 top-3" />

        {/* layer control */}
        <Card className="absolute right-3 top-3 w-64 bg-card/95 backdrop-blur">
          <CardHeader className="pb-1">
            <CardTitle className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-accent" /> Map layers
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <div role="radiogroup" aria-label="Choropleth layer" className="space-y-1">
              {LAYERS.map((l) => {
                const disabled = l.simulated && !resultsJobId && l.key !== "housing_prices";
                return (
                  <button
                    key={l.key}
                    role="radio"
                    aria-checked={layerKey === l.key}
                    disabled={disabled}
                    onClick={() => setLayerKey(l.key)}
                    className={cn(
                      "flex w-full items-center justify-between rounded px-2 py-1 text-left text-xs transition-colors disabled:opacity-40",
                      layerKey === l.key ? "bg-elevated text-fg" : "text-muted hover:text-fg",
                    )}
                  >
                    {l.label}
                    <Badge variant={l.simulated ? "simulated" : "observed"}>{l.simulated ? "sim" : "obs"}</Badge>
                  </button>
                );
              })}
            </div>
            <div className="space-y-1.5 border-t border-line pt-2 text-xs">
              {[
                ["Subway lines", showLines, setShowLines],
                ["Subway stations", showStations, setShowStations],
                ["Proposed interventions", showPolicies, setShowPolicies],
              ].map(([label, val, set]) => (
                <label key={label as string} className="flex items-center justify-between text-muted">
                  {label as string}
                  <Switch aria-label={`Toggle ${label as string}`} checked={val as boolean} onCheckedChange={set as (v: boolean) => void} />
                </label>
              ))}
            </div>
            {resultsJobId && metrics.data && (
              <div className="border-t border-line pt-2">
                <div className="flex justify-between text-[11px] text-muted">
                  <span>Simulated year</span>
                  <span className="tabular-nums text-fg">
                    {year ?? metrics.data.year} ({BASE_YEAR + (year ?? metrics.data.year)})
                  </span>
                </div>
                <Slider
                  aria-label="Simulation year"
                  min={0}
                  max={Math.max(maxYear, 1)}
                  step={1}
                  value={[year ?? metrics.data.year]}
                  onValueChange={(v) => setYear(v[0])}
                />
              </div>
            )}
          </CardContent>
        </Card>

        {/* legend */}
        {style && (
          <Card className="absolute bottom-8 right-3 w-64 bg-card/95 p-3 backdrop-blur" aria-label="Map legend">
            <div className="mb-1 flex items-center justify-between text-xs font-medium">
              {layer.label}
              <Badge variant={layer.simulated && resultsJobId ? "simulated" : "observed"}>{layer.simulated && resultsJobId ? "Simulated" : "Observed"}</Badge>
            </div>
            <div className="space-y-0.5">
              {style.legend.map((l) => (
                <div key={l.label} className="flex items-center gap-2 text-[11px] text-muted">
                  <span className="h-2.5 w-4 rounded-sm" style={{ background: l.color }} />
                  {l.label}
                </div>
              ))}
            </div>
            <div className="mt-1.5 text-[10px] leading-snug text-muted/80">{layer.source}</div>
          </Card>
        )}
      </div>

      {/* side panel */}
      <aside className="w-full shrink-0 space-y-3 overflow-y-auto border-l border-line bg-bg p-3 lg:w-[360px]">
        {inspect && (
          <Card>
            <CardHeader className="pb-1">
              <div>
                <CardTitle>{String(inspect.name)}</CardTitle>
                <div className="text-xs text-muted">
                  {String(inspect.zone_id)} · {String(inspect.borough)}
                </div>
              </div>
              <Button variant="ghost" size="icon" aria-label="Close zone details" onClick={() => setInspect(null)}>
                <X className="h-4 w-4" />
              </Button>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <ZStat label="Population (ACS)" v={fmtNumber(Number(inspect.population))} />
                <ZStat label="Median income" v={inspect.median_income != null ? fmtMoney(Number(inspect.median_income)) : "–"} />
                <ZStat label="Median gross rent" v={inspect.median_rent != null ? fmtMoney(Number(inspect.median_rent)) : "–"} />
                <ZStat label="Zoning (dominant)" v={String(inspect.dominant_zoning)} />
                <ZStat label="Residential units (PLUTO)" v={fmtNumber(Number(inspect.unitsres))} />
                <ZStat label="Near subway (800 m)" v={fmtPct(Number(inspect.pct_pop_near_station), 0)} />
                {inspect.gentrification_risk != null && <ZStat label="Gentrification risk (sim)" v={Number(inspect.gentrification_risk).toFixed(2)} />}
                {inspect.rent != null && <ZStat label="Simulated rent" v={fmtMoney(Number(inspect.rent))} />}
              </div>
              <Button size="sm" variant={selectedZones.includes(String(inspect.zone_id)) ? "secondary" : "accent"} className="w-full" onClick={() => toggleZone(String(inspect.zone_id))}>
                <MousePointerClick className="h-3.5 w-3.5" />
                {selectedZones.includes(String(inspect.zone_id)) ? "Remove from intervention selection" : "Select zone for intervention"}
              </Button>
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader className="pb-1">
            <CardTitle className="flex items-center gap-2">
              <Pencil className="h-4 w-4 text-accent" /> New intervention
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-xs text-muted">
              Draw a polygon (or a line for a transit corridor, a point for a station) with the tools at the top-left of the map, or click zones and select them.
            </p>
            <div className="space-y-1">
              <Label htmlFor="ptype">Intervention type</Label>
              <Select
                ariaLabel="Intervention type"
                value={ptype}
                onValueChange={setPtype}
                options={Object.entries(types.data?.types ?? {}).map(([k, v]) => ({ value: k, label: v.label }))}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="pname">Name</Label>
              <Input id="pname" value={pname} maxLength={120} placeholder="e.g. Long Island City rezoning" onChange={(e) => setPname(e.target.value)} />
            </div>
            {spec &&
              Object.entries(spec.params).map(([k, s]) => (
                <div key={k} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <Label>{k.replace(/_/g, " ")}</Label>
                    <span className="tabular-nums text-fg">{fmtNumber(pparams[k] ?? s.default, s.max <= 1 ? 2 : s.max <= 20 ? 1 : 0)}</span>
                  </div>
                  <Slider
                    aria-label={k}
                    min={s.min}
                    max={s.max}
                    step={(s.max - s.min) / 100}
                    value={[pparams[k] ?? s.default]}
                    onValueChange={(v) => setPparams((p) => ({ ...p, [k]: v[0] }))}
                  />
                </div>
              ))}
            <div className="rounded-md border border-line bg-sidebar p-2 text-xs text-muted">
              Geometry:{" "}
              {geometryOk ? (
                <span className="text-cyan-300">drawn {drawn!.geometry.type.toLowerCase()}</span>
              ) : selectedZones.length ? (
                <span className="text-cyan-300">{selectedZones.length} selected zone(s): {selectedZones.join(", ")}</span>
              ) : drawn ? (
                <span className="text-amber-300">a {drawn.geometry.type} is not valid for this intervention type</span>
              ) : (
                "none yet"
              )}
              {selectedZones.length > 0 && (
                <button className="ml-2 underline" onClick={() => setSelectedZones([])}>
                  clear
                </button>
              )}
            </div>
            <ErrorState error={saveError} />
            {saveOk && <div className="rounded-md border border-success/40 bg-success/10 p-2 text-xs text-emerald-200" role="status">{saveOk}</div>}
            <Button className="w-full" disabled={!canSave} onClick={savePolicy}>
              <Save className="h-4 w-4" /> {saving ? "Validating…" : "Save intervention"}
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-1">
            <CardTitle>Saved interventions</CardTitle>
            <Badge variant="accent">{selectedPolicyIds.length} selected</Badge>
          </CardHeader>
          <CardContent className="space-y-2">
            {policies.loading && <Loading />}
            <ErrorState error={policies.error} onRetry={policies.reload} />
            {policies.data?.length === 0 && <div className="text-xs text-muted">No interventions saved yet.</div>}
            {policies.data?.map((p) => (
              <div key={p.id} className="flex items-center gap-2 rounded-md border border-line bg-sidebar p-2 text-xs">
                <input
                  type="checkbox"
                  aria-label={`Include ${p.name} in next run`}
                  className="accent-cyan-500"
                  checked={selectedPolicyIds.includes(p.id)}
                  onChange={() => togglePolicy(p.id)}
                />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-fg">{p.name}</div>
                  <div className="truncate text-muted">{types.data?.types[p.type]?.label ?? p.type}</div>
                </div>
                <Button variant="ghost" size="icon" aria-label={`Show ${p.name} on map`} onClick={() => zoomToPolicy(p)}>
                  <Eye className="h-3.5 w-3.5" />
                </Button>
                <Button variant="ghost" size="icon" aria-label={`Delete ${p.name}`} onClick={() => deletePolicy(p.id)}>
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
            ))}
            <Button className="w-full" variant="secondary" disabled={selectedPolicyIds.length === 0} onClick={() => navigate("/simulation")}>
              <Play className="h-4 w-4" /> Simulate selected interventions
            </Button>
          </CardContent>
        </Card>
      </aside>
    </div>
  );
}

function ZStat({ label, v }: { label: string; v: string }) {
  return (
    <div className="rounded border border-line/60 bg-sidebar px-2 py-1">
      <div className="text-[10px] text-muted">{label}</div>
      <div className="tabular-nums text-fg">{v}</div>
    </div>
  );
}
