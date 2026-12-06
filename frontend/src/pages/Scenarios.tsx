import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, AlertTriangle } from "lucide-react";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Label, Select } from "@/components/ui";
import { EmptyState, ErrorState, Loading, PageHeader } from "@/components/common";
import { DataTable, DiffBars, TrendChart } from "@/components/charts";
import { useApi } from "@/lib/hooks";
import { useApp } from "@/lib/store";
import { ROLE } from "@/lib/palette";
import type { CompareResult, Scenario } from "@/lib/api";
import { fmtByUnit, fmtMoney, fmtNumber, fmtPct, fmtSigned } from "@/lib/utils";

const CHARTS: { key: string; title: string; fmt: (v: number) => string }[] = [
  { key: "avg_rent", title: "Average rent", fmt: fmtMoney },
  { key: "housing_units", title: "Housing units", fmt: (v) => fmtNumber(v) },
  { key: "share_cost_burdened", title: "Cost-burdened households", fmt: (v) => fmtPct(v) },
  { key: "avg_commute_min", title: "Average commute (min)", fmt: (v) => v.toFixed(1) },
  { key: "congestion_index", title: "Congestion index", fmt: (v) => v.toFixed(3) },
  { key: "gentrification_risk_mean", title: "Mean gentrification risk", fmt: (v) => v.toFixed(3) },
];

export default function Scenarios() {
  const { completedTick } = useApp();
  const list = useApi<{ scenarios: Scenario[] }>(`/api/scenarios?t=${completedTick}`);
  const done = (list.data?.scenarios ?? []).filter((s) => s.status === "completed");
  const [a, setA] = useState<string | undefined>();
  const [b, setB] = useState<string | undefined>();

  useEffect(() => {
    if (!done.length) return;
    if (!a) setA((done.find((s) => s.policy_ids.length === 0) ?? done[done.length - 1]).id);
    if (!b) setB((done.find((s) => s.policy_ids.length > 0) ?? done[0]).id);
  }, [done, a, b]);

  const cmp = useApi<CompareResult>(a && b && a !== b ? `/api/scenarios/compare?baseline=${a}&intervention=${b}` : null);
  const c = cmp.data;
  const opts = done.map((s) => ({ value: s.id, label: `${s.name} · seed ${s.params.seed} · ${fmtNumber(s.params.n_households)} agents` }));

  return (
    <>
      <PageHeader title="Scenario comparison" subtitle="Compare a baseline with an intervention scenario run from identical starting conditions (same seed, agents and assumptions). Differences are intervention − baseline." />
      <div className="grid gap-4 xl:grid-cols-[340px_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle>Select scenarios</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              {list.loading && <Loading />}
              <ErrorState error={list.error} onRetry={list.reload} />
              <div className="space-y-1">
                <Label>Baseline</Label>
                <Select ariaLabel="Baseline scenario" value={a} onValueChange={setA} options={opts} placeholder="Choose baseline" />
              </div>
              <div className="space-y-1">
                <Label>Intervention</Label>
                <Select ariaLabel="Intervention scenario" value={b} onValueChange={setB} options={opts} placeholder="Choose intervention" />
              </div>
              {a && a === b && <div className="text-xs text-amber-300">Pick two different scenarios.</div>}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Saved scenarios</CardTitle><Badge>{list.data?.scenarios.length ?? 0}</Badge></CardHeader>
            <CardContent>
              {list.data?.scenarios.length === 0 && (
                <EmptyState title="No scenarios yet" body="Run a baseline and an intervention from the Simulation panel with “Save as scenario” enabled." action={<Button asChild size="sm"><Link to="/simulation">Create scenario</Link></Button>} />
              )}
              <ul className="space-y-1.5 text-xs">
                {list.data?.scenarios.map((s) => (
                  <li key={s.id} className="rounded-md border border-line bg-sidebar p-2">
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-fg">{s.name}</span>
                      <Badge variant={s.status === "completed" ? "observed" : s.status === "failed" ? "danger" : "default"}>{s.status ?? "saved"}</Badge>
                    </div>
                    <div className="text-muted">seed {s.params.seed} · {fmtNumber(s.params.n_households)} agents · {s.params.years} years · {s.policy_ids.length} interventions</div>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>

        <div className="space-y-4">
          {done.length < 2 && !list.loading && (
            <Card><EmptyState title="At least two completed scenarios are needed" body="Run a baseline (no interventions) and an intervention scenario with the same seed." /></Card>
          )}
          {cmp.loading && <Loading label="Comparing scenarios…" />}
          <ErrorState error={cmp.error} onRetry={cmp.reload} />
          {c && (
            <>
              <Card className="flex flex-wrap items-center gap-3 p-3 text-xs">
                {c.identical_starting_conditions ? (
                  <span className="flex items-center gap-1.5 text-emerald-300"><CheckCircle2 className="h-4 w-4" /> Identical starting conditions (same seed, agents and start state)</span>
                ) : (
                  <span className="flex items-center gap-1.5 text-amber-300"><AlertTriangle className="h-4 w-4" /> Starting conditions differ — differences mix policy effects with initial-state differences</span>
                )}
                <span className="text-muted">{c.years_compared} years compared · {c.note}</span>
              </Card>
              <Card>
                <CardHeader><CardTitle>Final-year comparison</CardTitle><Badge variant="simulated">Simulated</Badge></CardHeader>
                <CardContent>
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="text-muted"><tr><th className="py-1 text-left font-medium">Metric</th><th className="text-right font-medium">Baseline</th><th className="text-right font-medium">Intervention</th><th className="text-right font-medium">Difference</th><th className="text-right font-medium">Relative</th></tr></thead>
                      <tbody>
                        {Object.entries(c.final).map(([k, v]) => (
                          <tr key={k} className="border-t border-line/60">
                            <td className="py-1">{v.label}</td>
                            <td className="text-right tabular-nums">{fmtByUnit(v.baseline, v.unit)}</td>
                            <td className="text-right tabular-nums">{fmtByUnit(v.intervention, v.unit)}</td>
                            <td className="text-right tabular-nums">{fmtSigned(v.diff, (x) => fmtByUnit(x, v.unit))}</td>
                            <td className="text-right tabular-nums text-muted">{v.rel_diff === null ? "–" : fmtSigned(v.rel_diff, (x) => fmtPct(x, 2))}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </CardContent>
              </Card>
              <DiffBars
                title="Relative difference, final year"
                description="(intervention − baseline) / baseline"
                data={Object.entries(c.final).filter(([, v]) => v.rel_diff !== null && Number.isFinite(v.rel_diff)).map(([, v]) => ({ label: v.label, value: v.rel_diff as number }))}
                format={(v) => fmtPct(v, 1)}
              />
              <div className="grid gap-4 xl:grid-cols-2">
                {CHARTS.map((ch) => (
                  <TrendChart
                    key={ch.key}
                    title={ch.title}
                    data={c.series}
                    series={[
                      { key: `${ch.key}_baseline`, label: "Baseline", color: ROLE.baseline },
                      { key: `${ch.key}_intervention`, label: "Intervention", color: ROLE.intervention },
                    ]}
                    format={ch.fmt}
                    height={180}
                  />
                ))}
              </div>
              <Card>
                <CardHeader><CardTitle>Largest zone-level differences (final year)</CardTitle></CardHeader>
                <CardContent>
                  <DataTable
                    data={[...c.zone_differences].sort((x, y) => Math.abs(Number(y.units ?? 0)) - Math.abs(Number(x.units ?? 0))).slice(0, 15)}
                    columns={[{ key: "zone_id", label: "zone" }, { key: "units", label: "Δ units" }, { key: "households", label: "Δ households" }, { key: "rent", label: "Δ rent ($)" }, { key: "transit_access", label: "Δ access" }, { key: "mean_commute_min", label: "Δ commute (min)" }, { key: "gentrification_risk", label: "Δ risk" }]}
                    format={(v) => fmtNumber(v, Math.abs(v) < 10 ? 3 : 0)}
                  />
                </CardContent>
              </Card>
            </>
          )}
        </div>
      </div>
    </>
  );
}
