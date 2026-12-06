import { Link } from "react-router-dom";
import { Activity, Map, Play } from "lucide-react";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { EmptyState, ErrorState, KpiCard, Loading, PageHeader } from "@/components/common";
import { TrendChart } from "@/components/charts";
import { useApi } from "@/lib/hooks";
import { useApp } from "@/lib/store";
import { ROLE, SERIES } from "@/lib/palette";
import type { Overview as OverviewT, Scenario } from "@/lib/api";
import { BASE_YEAR, fmtMoney, fmtNumber, fmtPct } from "@/lib/utils";

type Run = { job_id: string; label: string; status: string; created_at: string; finished_at: string | null; params: { n_households: number; years: number; seed: number } };

export default function Overview() {
  const { resultsJobId, completedTick } = useApp();
  const ov = useApi<OverviewT>(resultsJobId ? `/api/analytics/overview?job_id=${resultsJobId}&t=${completedTick}` : null);
  const runs = useApi<{ runs: Run[] }>(`/api/simulation/runs?t=${completedTick}`);
  const scenarios = useApi<{ scenarios: Scenario[] }>(`/api/scenarios?t=${completedTick}`);

  if (!resultsJobId) {
    return (
      <>
        <PageHeader title="Overview" subtitle="Citywide indicators from the latest completed simulation of New York City." />
        <Card>
          <EmptyState
            title="No simulation has been run yet"
            body="Configure agents and assumptions in the Simulation panel, or draw an intervention on the City Map, then run a scenario. KPIs and trends appear here once a run completes."
            action={
              <div className="flex gap-2">
                <Button asChild>
                  <Link to="/simulation">
                    <Play className="h-4 w-4" /> Configure simulation
                  </Link>
                </Button>
                <Button asChild variant="secondary">
                  <Link to="/map">
                    <Map className="h-4 w-4" /> Open city map
                  </Link>
                </Button>
              </div>
            }
          />
        </Card>
      </>
    );
  }

  const d = ov.data;
  const rentIndex = (() => {
    if (!d) return [];
    const obs = d.observed_history.rent;
    const ob = obs.find((r) => r.year === BASE_YEAR)?.zori_citywide;
    const sb = d.series[0]?.avg_rent as number | undefined;
    const rows: Record<number, Record<string, number | null>> = {};
    obs.forEach((r) => (rows[r.year] = { year: r.year, observed: ob ? (r.zori_citywide / ob) * 100 : null }));
    d.series.forEach((r) => {
      const y = BASE_YEAR + (r.year as number);
      rows[y] = { ...(rows[y] ?? { year: y }), simulated: sb ? ((r.avg_rent as number) / sb) * 100 : null };
    });
    return Object.values(rows).sort((a, b) => (a.year as number) - (b.year as number));
  })();
  const popIndex = (() => {
    if (!d) return [];
    const obs = d.observed_history.population;
    const ob = obs.find((r) => r.year === BASE_YEAR)?.population;
    const sb = d.series[0]?.population as number | undefined;
    const rows: Record<number, Record<string, number | null>> = {};
    obs.forEach((r) => (rows[r.year] = { year: r.year, observed: ob ? (r.population / ob) * 100 : null }));
    d.series.forEach((r) => {
      const y = BASE_YEAR + (r.year as number);
      rows[y] = { ...(rows[y] ?? { year: y }), simulated: sb ? ((r.population as number) / sb) * 100 : null };
    });
    return Object.values(rows).sort((a, b) => (a.year as number) - (b.year as number));
  })();

  return (
    <>
      <PageHeader
        title="Overview"
        subtitle={
          d ? (
            <>
              Run <span className="font-mono text-fg">{d.meta.job_id}</span> · {d.meta.label} · simulation year {d.year} ({BASE_YEAR + d.year}) ·{" "}
              {fmtNumber(d.agents.household_agents)} household, {fmtNumber(d.agents.worker_agents)} worker and {fmtNumber(d.agents.business_agents)} business agents (each household agent ≈{" "}
              {fmtNumber(d.unit_weight)} real households)
            </>
          ) : (
            "Loading latest simulation…"
          )
        }
        actions={
          <Button asChild variant="secondary" size="sm">
            <Link to="/simulation">
              <Play className="h-3.5 w-3.5" /> New run
            </Link>
          </Button>
        }
      />
      {ov.loading && !d && <Loading />}
      <ErrorState error={ov.error} onRetry={ov.reload} />
      {d && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-7">
            <KpiCard kpi={d.kpis.population} />
            <KpiCard kpi={d.kpis.avg_rent} invertGood />
            <KpiCard kpi={d.kpis.affordability_index} hint="share not cost-burdened" />
            <KpiCard kpi={d.kpis.congestion_index} invertGood hint="traffic index (v/c)" />
            <KpiCard kpi={d.kpis.gentrification_risk_mean} invertGood hint="estimated risk indicator" />
            <KpiCard kpi={d.kpis.business_count} />
            <Card className="p-4">
              <div className="text-xs font-medium text-muted">Simulation year</div>
              <div className="mt-2 text-2xl font-semibold tabular-nums">
                {d.year} <span className="text-sm font-normal text-muted">/ {BASE_YEAR + d.year}</span>
              </div>
              <div className="mt-1 text-xs text-muted">start year = ACS 2019–2023</div>
            </Card>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <TrendChart
              title="Rent index — observed history and simulated trajectory"
              description={`Index ${BASE_YEAR} = 100. Observed: Zillow ZORI (renter-weighted citywide). Simulated: unit-weighted average zone rent.`}
              data={rentIndex}
              series={[
                { key: "observed", label: "Observed (ZORI)", color: ROLE.observed },
                { key: "simulated", label: "Simulated", color: ROLE.simulated, dashed: true },
              ]}
              format={(v) => v.toFixed(1)}
              dataType="observed + simulated"
            />
            <TrendChart
              title="Population index — observed estimates and simulated trajectory"
              description={`Index ${BASE_YEAR} = 100. Observed: Census Population Estimates (5 boroughs). Simulated: household agents × size × weight.`}
              data={popIndex}
              series={[
                { key: "observed", label: "Observed (Census PEP)", color: ROLE.observed },
                { key: "simulated", label: "Simulated", color: ROLE.simulated, dashed: true },
              ]}
              format={(v) => v.toFixed(1)}
              dataType="observed + simulated"
            />
            <TrendChart
              title="Housing affordability & displacement"
              data={d.series}
              series={[
                { key: "share_cost_burdened", label: "Cost-burdened households", color: SERIES.blue },
                { key: "displacement_rate", label: "Displacement rate (per year)", color: SERIES.orange },
                { key: "vacancy_rate", label: "Vacancy rate", color: SERIES.aqua },
              ]}
              format={(v) => fmtPct(v)}
            />
            <TrendChart
              title="Average commute time"
              data={d.series.map((r) => ({ year: r.year, commute: r.avg_commute_min }))}
              series={[{ key: "commute", label: "Average commute (minutes)", color: SERIES.blue }]}
              format={(v) => `${v.toFixed(1)} min`}
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle>Interventions in this run</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {d.policies_applied.length === 0 && <div className="text-xs text-muted">Baseline run — no interventions applied.</div>}
                {d.policies_applied.map((p, i) => (
                  <div key={i} className="rounded-md border border-line bg-sidebar p-2">
                    <div className="font-medium">{p.policy}</div>
                    <div className="text-xs text-muted">
                      {p.type.replace(/_/g, " ")} · {p.zones.length} zone(s)
                    </div>
                    <div className="mt-1 text-xs text-muted">
                      {Object.entries(p.effects)
                        .map(([k, v]) => `${k.replace(/_/g, " ")}: ${fmtNumber(v)}`)
                        .join(" · ")}
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Scenario comparisons</CardTitle>
                <Button asChild size="sm" variant="ghost">
                  <Link to="/scenarios">Compare →</Link>
                </Button>
              </CardHeader>
              <CardContent>
                {scenarios.loading && <Loading />}
                {scenarios.data?.scenarios.length === 0 && <div className="text-xs text-muted">No saved scenarios yet.</div>}
                <ul className="space-y-1.5 text-sm">
                  {scenarios.data?.scenarios.slice(0, 6).map((s) => (
                    <li key={s.id} className="flex items-center justify-between gap-2">
                      <span className="truncate">{s.name}</span>
                      <span className="flex items-center gap-2 text-xs text-muted">
                        {s.policy_ids.length} policies
                        <Badge variant={s.status === "completed" ? "observed" : s.status === "failed" ? "danger" : "default"}>{s.status ?? "saved"}</Badge>
                      </span>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Recent simulation activity</CardTitle>
                <Activity className="h-4 w-4 text-muted" />
              </CardHeader>
              <CardContent>
                {runs.loading && <Loading />}
                <ErrorState error={runs.error} />
                <ul className="space-y-1.5 text-xs">
                  {runs.data?.runs.slice(0, 7).map((r) => (
                    <li key={r.job_id} className="flex items-center justify-between gap-2">
                      <span className="truncate">
                        <span className="font-mono text-muted">{r.job_id}</span> {r.label}
                      </span>
                      <span className="shrink-0 text-muted">
                        {fmtNumber(r.params.n_households)} agents · {r.params.years}y · <span className={r.status === "completed" ? "text-emerald-300" : r.status === "failed" ? "text-red-300" : "text-amber-300"}>{r.status}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          </div>
          <p className="text-[11px] text-muted">
            Average rent {fmtMoney(d.kpis.avg_rent.value)} is an ACS-based gross rent (all renters), whereas ZORI measures asking rents for new leases; the chart therefore compares growth indices, not levels.
          </p>
        </div>
      )}
    </>
  );
}
