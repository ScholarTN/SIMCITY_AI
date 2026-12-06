import { Link } from "react-router-dom";
import { Info } from "lucide-react";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { EmptyState, ErrorState, Loading, PageHeader } from "@/components/common";
import { DataTable, ShareBars, TrendChart } from "@/components/charts";
import { useApi } from "@/lib/hooks";
import { useApp } from "@/lib/store";
import { CATEGORICAL, SERIES } from "@/lib/palette";
import type { MetricDef, YearRow } from "@/lib/api";
import { fmtMoney, fmtNumber, fmtPct } from "@/lib/utils";

interface HousingResp {
  series: YearRow[];
  top_rent_increase: Record<string, number | string>[];
  top_units_added: Record<string, number | string>[];
  income_brackets: string[];
  income_distribution: { year: number; shares: number[] }[];
  population: { series: YearRow[] };
  economy: { series: YearRow[] };
}
interface TransportResp {
  series: YearRow[];
  most_congested: Record<string, number | string>[];
  observed_reference: { zones_compared: number; spearman_rho_start_year: number; note: string } | null;
}
interface GentResp {
  series: YearRow[];
  levels: Record<string, number>;
  mean_risk: number;
  weights: Record<string, number>;
  top_zones: Record<string, number | string>[];
  method: { label: string; caveat: string; components: Record<string, { threshold: number; definition: string }> };
}

export default function Analytics() {
  const { resultsJobId, completedTick } = useApp();
  const q = resultsJobId ? `?job_id=${resultsJobId}&t=${completedTick}` : null;
  const housing = useApi<HousingResp>(q && `/api/analytics/housing${q}`);
  const transport = useApi<TransportResp>(q && `/api/analytics/transport${q}`);
  const gent = useApi<GentResp>(q && `/api/analytics/gentrification${q}`);
  const defs = useApi<{ metrics: Record<string, MetricDef> }>("/api/analytics/metrics");

  if (!resultsJobId)
    return (
      <>
        <PageHeader title="Analytics" />
        <Card>
          <EmptyState title="No results to analyse" body="Run a simulation first." action={<Button asChild><Link to="/simulation">Go to simulation</Link></Button>} />
        </Card>
      </>
    );

  const h = housing.data;
  const t = transport.data;
  const g = gent.data;
  const incomeRows = h?.income_distribution.map((r) => ({ year: r.year, ...Object.fromEntries(h.income_brackets.map((b, i) => [b, r.shares?.[i] ?? 0])) })) ?? [];

  return (
    <>
      <PageHeader title="Analytics" subtitle={<>All indicators are computed from the outputs of run <span className="font-mono text-fg">{resultsJobId}</span>. Every metric has a definition, method, unit and limitations (see “Metric definitions”).</>} />
      {(housing.loading || transport.loading || gent.loading) && <Loading />}
      <ErrorState error={housing.error || transport.error || gent.error} onRetry={() => { housing.reload(); transport.reload(); gent.reload(); }} />
      <Tabs defaultValue="housing" className="space-y-4">
        <TabsList>
          <TabsTrigger value="housing">Housing</TabsTrigger>
          <TabsTrigger value="population">Population</TabsTrigger>
          <TabsTrigger value="transport">Transportation</TabsTrigger>
          <TabsTrigger value="economy">Business activity</TabsTrigger>
          <TabsTrigger value="displacement">Displacement</TabsTrigger>
          <TabsTrigger value="definitions">Metric definitions</TabsTrigger>
        </TabsList>

        <TabsContent value="housing" className="space-y-4">
          {h && (
            <div className="grid gap-4 xl:grid-cols-2">
              <TrendChart title="Average and median rent" data={h.series} series={[{ key: "avg_rent", label: "Average market rent", color: SERIES.blue }, { key: "median_rent", label: "Median rent paid by renters", color: SERIES.orange }]} format={fmtMoney} />
              <TrendChart title="Estimated home value (capitalised)" data={h.series} series={[{ key: "avg_home_value", label: "Value per unit", color: SERIES.blue }]} format={fmtMoney} />
              <TrendChart title="Housing supply" data={h.series} series={[{ key: "housing_units", label: "Housing units", color: SERIES.blue }]} format={(v) => fmtNumber(v)} />
              <TrendChart title="Availability" data={h.series} series={[{ key: "vacancy_rate", label: "Vacancy rate", color: SERIES.blue }, { key: "share_cost_burdened", label: "Cost-burdened share", color: SERIES.orange }]} format={(v) => fmtPct(v)} />
              <TrendChart title="Affordable units delivered" data={h.series} series={[{ key: "affordable_units", label: "Affordable units", color: SERIES.aqua }]} format={(v) => fmtNumber(v)} />
              <Card>
                <CardHeader><CardTitle>Zones with the largest simulated rent increase</CardTitle><Badge variant="simulated">Simulated</Badge></CardHeader>
                <CardContent>
                  <DataTable data={h.top_rent_increase} columns={[{ key: "zone_id", label: "zone" }, { key: "rent_start", label: "start rent" }, { key: "rent", label: "final rent" }, { key: "rent_change", label: "change", format: (v) => fmtPct(v) }, { key: "units_added", label: "units added", format: (v) => fmtNumber(v) }]} format={(v) => fmtNumber(v)} />
                </CardContent>
              </Card>
            </div>
          )}
        </TabsContent>

        <TabsContent value="population" className="space-y-4">
          {h && (
            <div className="grid gap-4 xl:grid-cols-2">
              <TrendChart title="Total simulated population" data={h.population.series} series={[{ key: "population", label: "Population", color: SERIES.blue }]} format={(v) => fmtNumber(v)} />
              <TrendChart title="Migration flows" description="Annual households (scaled)." data={h.population.series} series={[{ key: "in_migrants", label: "In-migrants", color: SERIES.blue }, { key: "out_migrants", label: "Out-migrants", color: SERIES.orange }, { key: "unmet_inmigration", label: "Unmet in-migration (priced out)", color: SERIES.magenta }]} format={(v) => fmtNumber(v)} />
              <ShareBars title="Income distribution (households by bracket)" data={incomeRows} keys={h.income_brackets} colors={CATEGORICAL} />
              <TrendChart title="Relocation rate" data={h.population.series} series={[{ key: "relocation_rate", label: "Moves within NYC / households", color: SERIES.blue }]} format={(v) => fmtPct(v)} />
            </div>
          )}
        </TabsContent>

        <TabsContent value="transport" className="space-y-4">
          {t && (
            <>
              <div className="grid gap-4 xl:grid-cols-2">
                <TrendChart title="Congestion index" data={t.series} series={[{ key: "congestion_index", label: "Volume / capacity", color: SERIES.orange }]} format={(v) => v.toFixed(3)} />
                <TrendChart title="Estimated commute time" data={t.series} series={[{ key: "avg_commute_min", label: "Minutes (one way)", color: SERIES.blue }]} format={(v) => `${v.toFixed(1)} min`} />
                <TrendChart title="Mode shares" data={t.series} series={[{ key: "mode_share_transit", label: "Transit", color: SERIES.blue }, { key: "mode_share_car", label: "Car", color: SERIES.orange }, { key: "mode_share_walk", label: "Walk", color: SERIES.aqua }]} format={(v) => fmtPct(v)} />
                <TrendChart title="Traffic demand" data={t.series} series={[{ key: "traffic_demand_vkm", label: "Car-commute vehicle-km / day", color: SERIES.orange }]} format={(v) => fmtNumber(v)} />
              </div>
              {t.observed_reference && (
                <Card className="p-4 text-sm">
                  <div className="flex items-center gap-2 font-medium"><Info className="h-4 w-4 text-accent" /> Observed traffic reference</div>
                  <p className="mt-1 text-xs text-muted">
                    Spearman rank correlation between simulated start-year commute traffic and observed NYC DOT counts across {t.observed_reference.zones_compared} zones:{" "}
                    <span className="font-semibold text-fg">ρ = {t.observed_reference.spearman_rho_start_year}</span>. {t.observed_reference.note}
                  </p>
                </Card>
              )}
            </>
          )}
        </TabsContent>

        <TabsContent value="economy" className="space-y-4">
          {h && (
            <div className="grid gap-4 xl:grid-cols-2">
              <TrendChart title="Business count" data={h.economy.series} series={[{ key: "business_count", label: "Business agents", color: SERIES.blue }]} format={(v) => fmtNumber(v)} />
              <TrendChart title="Openings and closures" data={h.economy.series} series={[{ key: "business_openings", label: "Openings", color: SERIES.blue }, { key: "business_closures", label: "Closures", color: SERIES.orange }]} format={(v) => fmtNumber(v)} />
              <TrendChart title="Employment (resident workers)" data={h.economy.series} series={[{ key: "employment", label: "Employed", color: SERIES.blue }]} format={(v) => fmtNumber(v)} />
              <TrendChart title="Local economic activity" data={h.economy.series} series={[{ key: "economic_activity", label: "Business revenue (nominal $)", color: SERIES.aqua }]} format={(v) => `$${fmtNumber(v)}`} />
            </div>
          )}
        </TabsContent>

        <TabsContent value="displacement" className="space-y-4">
          {g && (
            <>
              <Card className="border-warning/40 p-4 text-xs text-amber-100/90">
                <b>{g.method.label}.</b> {g.method.caveat}
              </Card>
              <div className="grid gap-4 xl:grid-cols-2">
                <TrendChart title="Displacement and housing burden" data={g.series} series={[{ key: "displacement_rate", label: "Displacement rate (per year)", color: SERIES.orange }, { key: "share_cost_burdened", label: "Cost-burdened share", color: SERIES.blue }]} format={(v) => fmtPct(v)} />
                <TrendChart title="Gentrification risk indicator (mean across zones)" data={g.series} series={[{ key: "gentrification_risk_mean", label: "Mean risk (0–1)", color: SERIES.orange }]} format={(v) => v.toFixed(3)} />
                <Card>
                  <CardHeader><CardTitle>Components and weights</CardTitle></CardHeader>
                  <CardContent className="space-y-1.5 text-xs">
                    {Object.entries(g.method.components).map(([k, c]) => (
                      <div key={k} className="flex gap-3">
                        <span className="w-10 shrink-0 tabular-nums text-fg">{fmtPct(g.weights[k], 0)}</span>
                        <span className="text-muted"><b className="text-fg">{k.replace(/_/g, " ")}</b> — {c.definition}</span>
                      </div>
                    ))}
                    <div className="pt-1 text-muted">Zones: {g.levels.low} low · {g.levels.moderate} moderate · {g.levels.high} high (≥ 0.5).</div>
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader><CardTitle>Highest-risk zones (final year)</CardTitle><Badge variant="simulated">Estimated</Badge></CardHeader>
                  <CardContent>
                    <DataTable data={g.top_zones} columns={[{ key: "zone_id", label: "zone" }, { key: "gentrification_risk", label: "risk" }, { key: "gc_rent_growth", label: "rent" }, { key: "gc_income_change", label: "income" }, { key: "gc_affordability_loss", label: "afford." }, { key: "gc_displacement", label: "displ." }]} format={(v) => v.toFixed(2)} />
                  </CardContent>
                </Card>
              </div>
            </>
          )}
        </TabsContent>

        <TabsContent value="definitions">
          <Card>
            <CardContent className="pt-4">
              {defs.loading && <Loading />}
              <div className="grid gap-3 lg:grid-cols-2">
                {Object.entries(defs.data?.metrics ?? {}).map(([k, m]) => (
                  <div key={k} className="rounded-md border border-line bg-sidebar p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-fg">{m.label}</span>
                      <span className="text-muted">{m.unit} · {m.category}</span>
                    </div>
                    <p className="mt-1 text-muted"><b className="text-fg/90">Definition:</b> {m.definition}</p>
                    <p className="text-muted"><b className="text-fg/90">Method:</b> {m.method}</p>
                    <p className="text-muted"><b className="text-fg/90">Limitations:</b> {m.limitations}</p>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </>
  );
}
