import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { AppProvider } from "@/lib/store";
import { AppRoutes } from "@/App";

// Fixtures are real responses captured from the running FastAPI backend
// (seed 7, 3,000 household agents, 5 years; baseline vs. intervention scenario).
import health from "./fixtures/health.json";
import runs from "./fixtures/simulation_runs.json";
import scenarios from "./fixtures/scenarios.json";
import dataStatus from "./fixtures/data_status.json";
import policies from "./fixtures/policies.json";
import policyTypes from "./fixtures/policies_types.json";
import metrics from "./fixtures/analytics_metrics.json";
import overview from "./fixtures/analytics_overview.json";
import housing from "./fixtures/analytics_housing.json";
import transport from "./fixtures/analytics_transport.json";
import gentrification from "./fixtures/analytics_gentrification.json";
import compare from "./fixtures/scenarios_compare.json";

export const fixtures = { health, runs, scenarios, dataStatus, policies, policyTypes, metrics, overview, housing, transport, gentrification, compare };

const EMPTY_FC = { type: "FeatureCollection", features: [] };

type Handler = (url: URL, init?: RequestInit) => { status?: number; body: unknown } | undefined;

export const defaultRoutes: Record<string, unknown> = {
  "/api/health": health,
  "/api/simulation/runs": runs,
  "/api/simulation/status": { jobs: [] },
  "/api/scenarios/compare": compare,
  "/api/scenarios": scenarios,
  "/api/data/status": dataStatus,
  "/api/policies/types": policyTypes,
  "/api/policies": policies,
  "/api/analytics/metrics": metrics,
  "/api/analytics/overview": overview,
  "/api/analytics/housing": housing,
  "/api/analytics/transport": transport,
  "/api/analytics/gentrification": gentrification,
  "/api/geospatial/zones": EMPTY_FC,
  "/api/geospatial/layers/stations": EMPTY_FC,
  "/api/geospatial/layers/subway_lines": EMPTY_FC,
  "/api/geospatial/zone-metrics": { year: 5, zones: [] },
};

/** Install a fetch mock. `override` can intercept any request first. */
export function mockApi(routes: Record<string, unknown> = defaultRoutes, override?: Handler) {
  const calls: { method: string; path: string; body?: unknown }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    calls.push({ method, path: url.pathname + url.search, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const o = override?.(url, init);
    if (o) return new Response(JSON.stringify(o.body), { status: o.status ?? 200, headers: { "Content-Type": "application/json" } });
    if (url.pathname in routes) return new Response(JSON.stringify(routes[url.pathname]), { status: 200, headers: { "Content-Type": "application/json" } });
    return new Response(JSON.stringify({ error: "not_found", message: `no mock for ${url.pathname}` }), { status: 404 });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}

export function renderApp(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppProvider>
        <AppRoutes />
      </AppProvider>
    </MemoryRouter>,
  );
}
