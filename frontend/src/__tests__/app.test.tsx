import { describe, expect, it } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { defaultRoutes, fixtures, mockApi, renderApp } from "./helpers";

describe("dashboard rendering", () => {
  it("renders the overview KPIs from the latest completed run", async () => {
    mockApi();
    renderApp("/");
    expect(await screen.findByText("Total simulated population")).toBeInTheDocument();
    expect(screen.getByText("Average rent")).toBeInTheDocument();
    expect(screen.getByText("Rent index — observed history and simulated trajectory")).toBeInTheDocument();
    // interventions applied in the fixture run are listed
    expect(screen.getByText("Long Island City industrial-to-residential rezoning")).toBeInTheDocument();
    expect(await screen.findByText(/API online · 262 zones/)).toBeInTheDocument();
  });

  it("shows an empty state when no run has completed", async () => {
    mockApi({ ...defaultRoutes, "/api/simulation/runs": { runs: [] } });
    renderApp("/");
    expect(await screen.findByText("No simulation has been run yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Configure simulation/ })).toHaveAttribute("href", "/simulation");
  });

  it("labels simulated and observed data", async () => {
    mockApi();
    renderApp("/");
    await screen.findByText("Total simulated population");
    expect(screen.getAllByText("Simulated").length).toBeGreaterThan(3);
    expect(screen.getAllByText("Observed").length).toBeGreaterThan(0);
  });

  it("navigates between pages from the sidebar", async () => {
    mockApi();
    renderApp("/");
    await screen.findByText("Total simulated population");
    await userEvent.click(screen.getAllByRole("link", { name: /Data Sources/ })[0]);
    expect(await screen.findByText("Data sources & provenance")).toBeInTheDocument();
    expect(screen.getByText("PLUTO — aggregated to 2020 census tract")).toBeInTheDocument();
    expect(screen.getByText("ACS 2019–2023 5-Year, table B25064")).toBeInTheDocument();
  });
});

describe("error states", () => {
  it("shows an error with retry when the analytics API fails, and recovers", async () => {
    let fail = true;
    mockApi(defaultRoutes, (url) => (fail && url.pathname === "/api/analytics/overview" ? { status: 500, body: { error: "internal_error", message: "simulated outage" } } : undefined));
    renderApp("/");
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("simulated outage")).toBeInTheDocument();
    fail = false;
    await userEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Total simulated population")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("reports an unreachable backend", async () => {
    mockApi(defaultRoutes, (url) => (url.pathname === "/api/health" ? { status: 503, body: { error: "down", message: "down" } } : undefined));
    renderApp("/");
    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
  });

  it("surfaces backend validation errors on the simulation page", async () => {
    mockApi(defaultRoutes, (url, init) =>
      url.pathname === "/api/scenarios" && init?.method === "POST"
        ? { status: 422, body: { error: "validation_error", message: "request validation failed", details: [{ loc: ["body", "params", "n_households"], msg: "Input should be less than or equal to 10000" }] } }
        : undefined,
    );
    renderApp("/simulation");
    await userEvent.click(await screen.findByRole("button", { name: /Run/ }));
    expect(await screen.findByText(/n_households: Input should be less than or equal to 10000/)).toBeInTheDocument();
  });
});

describe("simulation controls", () => {
  it("submits a scenario run with the configured parameters and selected interventions", async () => {
    const calls = mockApi(defaultRoutes, (url, init) => {
      if (url.pathname === "/api/scenarios" && init?.method === "POST") return { status: 201, body: { ...fixtures.scenarios.scenarios[0], id: "abc123abc123", job_id: "feedfeedfeed", status: "queued" } };
      if (url.pathname === "/api/simulation/status" && url.searchParams.get("job_id"))
        return { body: { job_id: "feedfeedfeed", label: "Test", status: "running", progress: 0.4, year: 2, years: 5, stage: "year 2", created_at: "2026-12-06T00:00:00Z", n_households: 1000 } };
      return undefined;
    });
    renderApp("/simulation");
    // select the first saved intervention
    const checkbox = (await screen.findAllByRole("checkbox"))[0];
    await userEvent.click(checkbox);
    await userEvent.click(screen.getByRole("button", { name: /Run/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/scenarios")).toBe(true));
    const post = calls.find((c) => c.method === "POST" && c.path === "/api/scenarios")!;
    const body = post.body as { params: { n_households: number; seed: number }; policy_ids: string[]; run: boolean };
    expect(body.run).toBe(true);
    expect(body.params.n_households).toBeGreaterThanOrEqual(200);
    expect(body.policy_ids).toHaveLength(1);
    // status polling shows progress and enables pause
    expect(await screen.findByText("running")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Pause/ })).toBeEnabled();
  });

  it("sends pause and reset commands for the active job", async () => {
    let status = "running";
    const calls = mockApi(defaultRoutes, (url, init) => {
      if (url.pathname === "/api/simulation/run" && init?.method === "POST") return { status: 202, body: { job_id: "feedfeedfeed", status: "queued" } };
      if (url.pathname === "/api/simulation/pause") { status = "paused"; return { body: { job_id: "feedfeedfeed", status } }; }
      if (url.pathname === "/api/simulation/reset") return { body: { job_id: "feedfeedfeed", status: "cancelled" } };
      if (url.pathname === "/api/simulation/status" && url.searchParams.get("job_id"))
        return { body: { job_id: "feedfeedfeed", label: "Baseline", status, progress: 0.2, year: 1, years: 5, stage: "", created_at: "2026-12-06T00:00:00Z", n_households: 1000 } };
      return undefined;
    });
    renderApp("/simulation");
    await userEvent.click(await screen.findByRole("switch", { name: "Save as scenario" }));
    await userEvent.click(screen.getByRole("button", { name: /Run/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Pause/ }));
    expect(await screen.findByRole("button", { name: /Resume/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Reset$/ }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/simulation/reset")).toBe(true));
    expect(calls.find((c) => c.path === "/api/simulation/pause")!.body).toEqual({ job_id: "feedfeedfeed" });
  });
});

describe("map controls", () => {
  it("renders the layer panel and switches the active layer and legend", async () => {
    mockApi();
    renderApp("/map");
    expect(await screen.findByText("Map layers", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByTestId("map-container")).toBeInTheDocument();
    const radio = screen.getByRole("radio", { name: /Gentrification risk/ });
    expect(radio).toHaveAttribute("aria-checked", "false");
    await userEvent.click(radio);
    await waitFor(() => expect(radio).toHaveAttribute("aria-checked", "true"));
    expect(screen.getByRole("radio", { name: /Existing zoning/ })).toHaveAttribute("aria-checked", "false");
    // overlay toggles
    const lines = screen.getByRole("switch", { name: /Subway lines/ });
    expect(lines).toBeChecked();
    await userEvent.click(lines);
    expect(lines).not.toBeChecked();
  });

  it("lists saved interventions and keeps save disabled until a geometry exists", async () => {
    mockApi();
    renderApp("/map");
    expect(await screen.findByText("Queens–Brooklyn transit corridor", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save intervention/ })).toBeDisabled();
  });
});

describe("scenario selection and analytics", () => {
  it("compares baseline and intervention scenarios", async () => {
    const calls = mockApi();
    renderApp("/scenarios");
    expect(await screen.findByText(/Identical starting conditions/)).toBeInTheDocument();
    expect(screen.getByText("Final-year comparison")).toBeInTheDocument();
    const cmp = calls.find((c) => c.path.startsWith("/api/scenarios/compare"))!;
    expect(cmp.path).toContain("baseline=c9440969c25f");
    expect(cmp.path).toContain("intervention=4db9657cc703");
    expect(screen.getByText("Largest zone-level differences (final year)")).toBeInTheDocument();
  });

  it("updates analytics when switching tabs", async () => {
    mockApi();
    renderApp("/analytics");
    expect(await screen.findByText("Average and median rent")).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Transportation" }));
    await userEvent.click(screen.getByRole("tab", { name: "Transportation" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Transportation" })).toHaveAttribute("data-state", "active"));
    expect(screen.queryByText("Average and median rent")).not.toBeInTheDocument();
  });

  it("builds export links for CSV and PDF reports", async () => {
    mockApi();
    renderApp("/reports");
    const csv = await screen.findByRole("link", { name: /CSV/ });
    expect(csv.getAttribute("href")).toMatch(/\/api\/reports\/export\?job_id=[a-f0-9]+&format=csv/);
    expect(screen.getByRole("link", { name: /PDF/ }).getAttribute("href")).toContain("format=pdf");
  });
});
