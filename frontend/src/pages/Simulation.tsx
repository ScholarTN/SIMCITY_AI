import { useState } from "react";
import { Link } from "react-router-dom";
import { Pause, Play, RotateCcw, StepForward } from "lucide-react";
import { Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input, Label, Progress, Slider, Switch } from "@/components/ui";
import { ErrorState, PageHeader } from "@/components/common";
import { ApiError, DEFAULT_PARAMS, post, type JobStatus, type Policy, type Scenario, type SimParams } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useApp } from "@/lib/store";
import { fmtNumber } from "@/lib/utils";

interface ParamSpec {
  key: keyof SimParams;
  label: string;
  min: number;
  max: number;
  step: number;
  fmt: (v: number) => string;
  help: string;
}

const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

const GROUPS: { title: string; description: string; params: ParamSpec[] }[] = [
  {
    title: "Run configuration",
    description: "Agent population, horizon and random seed. Identical seeds and inputs reproduce identical results.",
    params: [
      { key: "n_households", label: "Household agents", min: 200, max: 10000, step: 100, fmt: (v) => fmtNumber(v), help: "Workers, businesses and landlords are derived (≈1.2 workers per household, 1 business per 4 households)." },
      { key: "years", label: "Simulation duration (years)", min: 1, max: 10, step: 1, fmt: (v) => `${v}`, help: "Annual steps." },
    ],
  },
  {
    title: "Economic assumptions",
    description: "Exogenous growth rates applied each simulated year.",
    params: [
      { key: "population_growth", label: "Population growth (net in-migration)", min: -0.02, max: 0.03, step: 0.001, fmt: pct, help: "Annual net change in households before housing constraints." },
      { key: "economic_growth", label: "Economic growth (real)", min: -0.05, max: 0.06, step: 0.0025, fmt: pct, help: "Real growth of incomes and firm revenues." },
      { key: "wage_inflation", label: "Wage / cost inflation", min: 0, max: 0.08, step: 0.0025, fmt: pct, help: "Nominal growth of business operating costs." },
    ],
  },
  {
    title: "Housing market & development",
    description: "How landlords price units and developers respond to zoning capacity.",
    params: [
      { key: "rent_inflation", label: "Baseline rent drift", min: 0, max: 0.08, step: 0.0025, fmt: pct, help: "Nominal rent growth at balanced demand." },
      { key: "rental_price_elasticity", label: "Rental price elasticity", min: 0, max: 2, step: 0.05, fmt: (v) => v.toFixed(2), help: "Rent response to excess demand (demand ratio − 1)." },
      { key: "housing_development_rate", label: "Housing development rate", min: 0, max: 0.05, step: 0.001, fmt: pct, help: "Max share of stock started per year where feasible." },
      { key: "rezoning_buildout_rate", label: "Rezoning build-out rate", min: 0, max: 0.5, step: 0.01, fmt: pct, help: "Share of intervention-created capacity started per feasible year." },
      { key: "construction_cost_per_unit", label: "Construction cost per unit", min: 150000, max: 900000, step: 10000, fmt: (v) => `$${fmtNumber(v)}`, help: "Development feasibility threshold." },
      { key: "affordable_share", label: "Affordable housing allocation", min: 0, max: 0.6, step: 0.01, fmt: pct, help: "Share of new construction that is income-restricted." },
      { key: "relocation_sensitivity", label: "Household relocation sensitivity", min: 0.2, max: 3, step: 0.05, fmt: (v) => `${v.toFixed(2)}×`, help: "Scales how readily households consider moving." },
    ],
  },
  {
    title: "Transportation",
    description: "Citywide transit investment (map-drawn corridors and stations are added as interventions).",
    params: [
      { key: "transportation_investment", label: "Transit service investment", min: 0, max: 1, step: 0.05, fmt: pct, help: "Increases frequency (station departures) and cuts waiting time citywide." },
    ],
  },
];

export default function Simulation() {
  const { activeJob, setActiveJobId, selectedPolicyIds, togglePolicy, completedTick } = useApp();
  const [params, setParams] = useState<SimParams>(DEFAULT_PARAMS);
  const [label, setLabel] = useState("");
  const [saveScenario, setSaveScenario] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const policies = useApi<Policy[]>("/api/policies");
  const jobs = useApi<{ jobs: JobStatus[] }>(`/api/simulation/status?t=${completedTick}&a=${activeJob?.status ?? ""}`);

  const running = activeJob && ["queued", "running", "paused"].includes(activeJob.status);
  const name = label.trim() || (selectedPolicyIds.length ? `Intervention (${selectedPolicyIds.length} policies)` : "Baseline");

  async function run() {
    setBusy(true);
    setError(null);
    try {
      if (saveScenario) {
        const sc = await post<Scenario>("/api/scenarios", { name, params, policy_ids: selectedPolicyIds, run: true });
        setActiveJobId(sc.job_id);
      } else {
        const j = await post<JobStatus>("/api/simulation/run", { params, policy_ids: selectedPolicyIds, label: name });
        setActiveJobId(j.job_id);
      }
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  async function control(action: "pause" | "resume" | "reset") {
    if (!activeJob) return;
    setError(null);
    try {
      await post<JobStatus>(`/api/simulation/${action}`, { job_id: activeJob.job_id });
      if (action === "reset") {
        setActiveJobId(null);
        jobs.reload();
      } else setActiveJobId(activeJob.job_id);
    } catch (e) {
      setError(e as ApiError);
    }
  }

  return (
    <>
      <PageHeader
        title="Simulation control panel"
        subtitle="Configure the agent population and assumptions, choose interventions, then run, pause, resume or reset the Mesa simulation. Runs execute as background jobs."
      />
      <div className="grid gap-4 xl:grid-cols-[1fr_380px]">
        <div className="grid gap-4 md:grid-cols-2">
          {GROUPS.map((g) => (
            <Card key={g.title}>
              <CardHeader>
                <div>
                  <CardTitle>{g.title}</CardTitle>
                  <CardDescription className="mt-0.5">{g.description}</CardDescription>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                {g.params.map((p) => (
                  <div key={p.key} className="space-y-1" title={p.help}>
                    <div className="flex items-baseline justify-between">
                      <Label>{p.label}</Label>
                      <span className="text-sm tabular-nums">{p.fmt(params[p.key])}</span>
                    </div>
                    <Slider aria-label={p.label} min={p.min} max={p.max} step={p.step} value={[params[p.key]]} onValueChange={(v) => setParams((x) => ({ ...x, [p.key]: v[0] }))} />
                    <div className="text-[11px] text-muted/80">{p.help}</div>
                  </div>
                ))}
                {g.title === "Run configuration" && (
                  <div className="space-y-1">
                    <Label htmlFor="seed">Random seed</Label>
                    <Input
                      id="seed"
                      type="number"
                      min={0}
                      max={2147483647}
                      value={params.seed}
                      onChange={(e) => setParams((x) => ({ ...x, seed: Math.max(0, Math.min(2147483647, Math.floor(Number(e.target.value) || 0))) }))}
                    />
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Run</CardTitle>
              <Button variant="ghost" size="sm" onClick={() => setParams(DEFAULT_PARAMS)}>
                Reset parameters
              </Button>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="label">Scenario name</Label>
                <Input id="label" placeholder={name} value={label} maxLength={120} onChange={(e) => setLabel(e.target.value)} />
              </div>
              <div>
                <div className="mb-1 flex items-center justify-between">
                  <Label>Interventions in this run</Label>
                  <Link to="/map" className="text-xs text-accent hover:underline">
                    Draw on map →
                  </Link>
                </div>
                <div className="max-h-40 space-y-1 overflow-y-auto">
                  {policies.data?.length === 0 && <div className="text-xs text-muted">None saved — this will be a baseline run.</div>}
                  {policies.data?.map((p) => (
                    <label key={p.id} className="flex items-center gap-2 text-xs">
                      <input type="checkbox" className="accent-cyan-500" checked={selectedPolicyIds.includes(p.id)} onChange={() => togglePolicy(p.id)} />
                      <span className="truncate">{p.name}</span>
                      <span className="ml-auto shrink-0 text-muted">{p.type.replace(/_/g, " ")}</span>
                    </label>
                  ))}
                </div>
              </div>
              <label className="flex items-center justify-between text-xs text-muted">
                Save as scenario (for comparison)
                <Switch aria-label="Save as scenario" checked={saveScenario} onCheckedChange={setSaveScenario} />
              </label>
              <ErrorState error={error} />
              <div className="grid grid-cols-2 gap-2">
                <Button onClick={run} disabled={busy || !!running}>
                  <Play className="h-4 w-4" /> Run
                </Button>
                {activeJob?.status === "paused" ? (
                  <Button variant="secondary" onClick={() => control("resume")}>
                    <StepForward className="h-4 w-4" /> Resume
                  </Button>
                ) : (
                  <Button variant="secondary" onClick={() => control("pause")} disabled={!running}>
                    <Pause className="h-4 w-4" /> Pause
                  </Button>
                )}
                <Button variant="danger" className="col-span-2" onClick={() => control("reset")} disabled={!activeJob}>
                  <RotateCcw className="h-4 w-4" /> Reset
                </Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Simulation status</CardTitle>
              {activeJob && <Badge variant={activeJob.status === "completed" ? "observed" : activeJob.status === "failed" ? "danger" : "accent"}>{activeJob.status}</Badge>}
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {!activeJob && <div className="text-xs text-muted">No active run. Configure and press Run.</div>}
              {activeJob && (
                <>
                  <div className="flex justify-between text-xs text-muted">
                    <span>
                      {activeJob.label} · <span className="font-mono">{activeJob.job_id}</span>
                    </span>
                    <span className="tabular-nums">{Math.round(activeJob.progress * 100)}%</span>
                  </div>
                  <Progress value={activeJob.progress} />
                  <div className="text-xs text-muted">
                    Year {activeJob.year} of {activeJob.years} · stage: {activeJob.stage} · {fmtNumber(activeJob.n_households)} household agents
                  </div>
                  {activeJob.error && <ErrorState error={new Error(activeJob.error)} />}
                  {activeJob.status === "completed" && (
                    <div className="flex gap-2 pt-1">
                      <Button asChild size="sm" variant="accent">
                        <Link to="/">View dashboard</Link>
                      </Button>
                      <Button asChild size="sm" variant="secondary">
                        <Link to="/scenarios">Compare scenarios</Link>
                      </Button>
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Jobs this session</CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="space-y-1 text-xs">
                {(jobs.data?.jobs ?? []).slice(0, 8).map((j) => (
                  <li key={j.job_id} className="flex items-center justify-between gap-2">
                    <button className="truncate text-left hover:text-accent" onClick={() => setActiveJobId(j.job_id)}>
                      <span className="font-mono text-muted">{j.job_id}</span> {j.label}
                    </button>
                    <span className="shrink-0 text-muted">{j.status}</span>
                  </li>
                ))}
                {jobs.data?.jobs.length === 0 && <li className="text-muted">No jobs yet.</li>}
              </ul>
            </CardContent>
          </Card>
        </div>
      </div>
    </>
  );
}
