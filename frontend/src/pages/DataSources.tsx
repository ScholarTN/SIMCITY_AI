import { ExternalLink } from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { ErrorState, Loading, PageHeader } from "@/components/common";
import { useApi } from "@/lib/hooks";
import type { Provenance } from "@/lib/api";
import { fmtNumber } from "@/lib/utils";

const statusVariant = (s: string) => (s === "processed" ? "observed" : s === "unavailable" ? "danger" : "warning");

export default function DataSources() {
  const p = useApi<Provenance>("/api/data/status");
  const d = p.data;
  return (
    <>
      <PageHeader
        title="Data sources & provenance"
        subtitle="Every dataset used to initialise and validate the simulation, with source, licence, download date, coverage, record counts, missing-data handling and processing status. Observed inputs are never invented; missing values are recorded, not filled, except where a flagged imputation is listed below."
      />
      {p.loading && <Loading />}
      <ErrorState error={p.error} onRetry={p.reload} />
      {d && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Card className="p-4"><div className="text-xs text-muted">Datasets</div><div className="text-2xl font-semibold">{d.datasets.length}</div></Card>
            <Card className="p-4"><div className="text-xs text-muted">Processed</div><div className="text-2xl font-semibold">{d.datasets.filter((x) => x.processing_status === "processed").length}</div></Card>
            <Card className="p-4"><div className="text-xs text-muted">Simulation zones</div><div className="text-2xl font-semibold">{d.zones} <span className="text-sm font-normal text-muted">({d.residential_zones} residential)</span></div></Card>
            <Card className="p-4"><div className="text-xs text-muted">Pipeline run</div><div className="text-sm font-semibold">{new Date(d.generated_at).toLocaleString()}</div></Card>
          </div>
          <Card>
            <CardHeader><CardTitle>Datasets</CardTitle></CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full min-w-[1000px] text-xs">
                <thead className="text-left text-muted">
                  <tr>
                    <th className="py-1.5 font-medium">Dataset</th>
                    <th className="font-medium">Source organisation</th>
                    <th className="font-medium">Downloaded</th>
                    <th className="font-medium">Coverage</th>
                    <th className="text-right font-medium">Records processed</th>
                    <th className="pl-3 font-medium">Missing data</th>
                    <th className="font-medium">Status</th>
                    <th className="font-medium">Licence</th>
                  </tr>
                </thead>
                <tbody>
                  {d.datasets.map((x) => (
                    <tr key={x.key} className="border-t border-line/60 align-top">
                      <td className="py-2 pr-3">
                        <div className="font-medium text-fg">{x.name}</div>
                        <div className="text-muted">{x.purpose}</div>
                        {x.landing_page && (
                          <a href={x.landing_page} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-accent hover:underline">
                            source <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                        {x.required && <Badge className="ml-2">required</Badge>}
                      </td>
                      <td className="pr-3 text-muted">{x.organization}</td>
                      <td className="pr-3 tabular-nums text-muted">{x.downloaded_at ? x.downloaded_at.slice(0, 10) : "–"}</td>
                      <td className="pr-3 text-muted">{x.coverage}{x.detail && <div className="mt-0.5 text-muted/80">{x.detail}</div>}</td>
                      <td className="text-right tabular-nums">{x.records_processed ? fmtNumber(x.records_processed) : "–"}{x.records_raw ? <div className="text-muted">of {fmtNumber(x.records_raw)} raw</div> : null}</td>
                      <td className="pl-3 pr-3 text-muted">
                        {x.missing_values && Object.entries(x.missing_values).map(([k, v]) => <div key={k}>{k}: {v} missing</div>)}
                        {x.missing_note && <div className="text-muted/80">{x.missing_note}</div>}
                        {x.status_note && <div className="text-amber-300/90">{x.status_note}</div>}
                      </td>
                      <td className="pr-3"><Badge variant={statusVariant(x.processing_status)}>{x.processing_status}</Badge><div className="mt-1 text-muted">{x.download_status}</div></td>
                      <td className="text-muted">{x.license}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader><CardTitle>Imputation (flagged)</CardTitle></CardHeader>
              <CardContent className="text-xs text-muted">
                <p>{d.imputation.method}</p>
                <p className="mt-2">Zones with imputed income: <b className="text-fg">{d.imputation.median_income_imputed_zones}</b> · imputed rent: <b className="text-fg">{d.imputation.median_rent_imputed_zones}</b></p>
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle>Derived indicators</CardTitle></CardHeader>
              <CardContent className="space-y-1.5 text-xs text-muted">
                {d.derived_indicators.map((x) => (
                  <div key={x.name}><b className="text-fg">{x.name}</b> <Badge>{x.type}</Badge> — {x.method}</div>
                ))}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
