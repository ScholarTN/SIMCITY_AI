import { useEffect, useState } from "react";
import { Download, FileSpreadsheet, FileText } from "lucide-react";
import { Button, Card, CardContent, CardHeader, CardTitle, Label, Select } from "@/components/ui";
import { EmptyState, ErrorState, Loading, PageHeader } from "@/components/common";
import { API_BASE } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useApp } from "@/lib/store";

type Run = { job_id: string; label: string; status: string; params: { seed: number; n_households: number; years: number } };

export default function Reports() {
  const { resultsJobId, completedTick } = useApp();
  const runs = useApi<{ runs: Run[] }>(`/api/simulation/runs?t=${completedTick}`);
  const done = (runs.data?.runs ?? []).filter((r) => r.status === "completed");
  const [job, setJob] = useState<string | undefined>();
  const [cmp, setCmp] = useState<string>("none");
  useEffect(() => {
    if (!job && (resultsJobId || done[0])) setJob(resultsJobId ?? done[0].job_id);
  }, [job, resultsJobId, done]);

  const opts = done.map((r) => ({ value: r.job_id, label: `${r.label} (${r.job_id}) · seed ${r.params.seed}` }));
  const url = (fmt: "csv" | "pdf") => `${API_BASE}/api/reports/export?job_id=${job}&format=${fmt}${cmp !== "none" ? `&compare_to=${cmp}` : ""}`;

  return (
    <>
      <PageHeader title="Reports" subtitle="Export simulation results as CSV (citywide yearly metrics, final-year zone table, comparison) or as a PDF report. Both include the methodology and limitations." />
      {runs.loading && <Loading />}
      <ErrorState error={runs.error} onRetry={runs.reload} />
      {!runs.loading && done.length === 0 && <Card><EmptyState title="No completed runs to export" body="Run a simulation first." /></Card>}
      {done.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-[420px_1fr]">
          <Card>
            <CardHeader><CardTitle>Export</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1">
                <Label>Run</Label>
                <Select ariaLabel="Run to export" value={job} onValueChange={setJob} options={opts} />
              </div>
              <div className="space-y-1">
                <Label>Compare against (baseline, optional)</Label>
                <Select ariaLabel="Comparison baseline" value={cmp} onValueChange={setCmp} options={[{ value: "none", label: "No comparison" }, ...opts.filter((o) => o.value !== job)]} />
              </div>
              <div className="grid grid-cols-2 gap-2 pt-1">
                <Button asChild disabled={!job}>
                  <a href={url("csv")} download>
                    <FileSpreadsheet className="h-4 w-4" /> CSV
                  </a>
                </Button>
                <Button asChild variant="secondary" disabled={!job}>
                  <a href={url("pdf")} download>
                    <FileText className="h-4 w-4" /> PDF
                  </a>
                </Button>
              </div>
              <p className="flex items-center gap-1.5 text-[11px] text-muted"><Download className="h-3 w-3" /> Files are generated on the server from stored run results.</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Methodology & limitations included in every report</CardTitle></CardHeader>
            <CardContent className="space-y-2 text-xs text-muted">
              <p>SimCity AI is a geospatial agent-based model (Mesa) of New York City’s 262 Neighborhood Tabulation Areas, initialised from ACS 2019–2023, PLUTO, MTA GTFS and Zillow ZORI data. Household, worker, business and landlord/developer agents interact annually; interventions change zoning capacity, commercial space and the transit network.</p>
              <ul className="list-disc space-y-1 pl-4">
                <li>Outputs are modelled scenarios, not forecasts; see the model-validation report for back-test results.</li>
                <li>Each agent represents thousands of households; small-zone results are noisy at low agent counts.</li>
                <li>Behavioural parameters are assumptions partly calibrated on historical rent and population data.</li>
                <li>Rent regulation, public housing, evictions, regional commuting and freight are simplified or omitted.</li>
                <li>The gentrification indicator is an estimated risk indicator, not evidence that displacement occurred.</li>
              </ul>
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}
