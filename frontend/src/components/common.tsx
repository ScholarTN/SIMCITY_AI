import type { ReactNode } from "react";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, Inbox, Loader2, Minus } from "lucide-react";
import { Badge, Button, Card } from "@/components/ui";
import { cn, fmtByUnit, fmtPct } from "@/lib/utils";
import type { ApiError, Kpi } from "@/lib/api";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Loading({ label = "Loading…", className }: { label?: string; className?: string }) {
  return (
    <div role="status" className={cn("flex items-center justify-center gap-2 py-10 text-sm text-muted", className)}>
      <Loader2 className="h-4 w-4 animate-spin text-accent" /> {label}
    </div>
  );
}

export function ErrorState({ error, onRetry, className }: { error: ApiError | Error | null; onRetry?: () => void; className?: string }) {
  if (!error) return null;
  return (
    <div role="alert" className={cn("flex items-start gap-3 rounded-md border border-danger/40 bg-danger/10 p-3 text-sm", className)}>
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-300" />
      <div className="flex-1">
        <div className="font-medium text-red-200">Something went wrong</div>
        <div className="text-red-200/80">{error.message}</div>
      </div>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function EmptyState({ title, body, action }: { title: string; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
      <Inbox className="h-7 w-7 text-muted/60" />
      <div className="text-sm font-medium">{title}</div>
      {body && <div className="max-w-md text-xs text-muted">{body}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function DataTypeBadge({ type }: { type: string }) {
  const observed = type.startsWith("observed") || type.startsWith("derived");
  return <Badge variant={observed ? "observed" : "simulated"}>{observed ? "Observed" : "Simulated"}</Badge>;
}

export function KpiCard({ kpi, hint, invertGood = false }: { kpi: Kpi | undefined; hint?: string; invertGood?: boolean }) {
  if (!kpi) return null;
  const rel = kpi.rel_change;
  const Icon = rel === null || Math.abs(rel) < 1e-4 ? Minus : rel > 0 ? ArrowUpRight : ArrowDownRight;
  const good = rel === null ? null : invertGood ? rel < 0 : rel > 0;
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="text-xs font-medium text-muted">{kpi.label}</div>
        <DataTypeBadge type={kpi.type} />
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{fmtByUnit(kpi.value, kpi.unit)}</div>
      <div className="mt-1 flex items-center gap-1 text-xs text-muted">
        <Icon className={cn("h-3.5 w-3.5", good === null ? "" : good ? "text-emerald-300" : "text-amber-300")} />
        <span className="tabular-nums">{rel === null ? "–" : `${rel >= 0 ? "+" : ""}${fmtPct(rel)}`}</span>
        <span>since start year</span>
      </div>
      {hint && <div className="mt-1 text-[11px] text-muted/80">{hint}</div>}
    </Card>
  );
}

export function Legend({ items }: { items: { color: string; label: string; dashed?: boolean }[] }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4" style={{ background: i.dashed ? `repeating-linear-gradient(90deg, ${i.color} 0 4px, transparent 4px 7px)` : i.color }} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div>
      <div className="text-[11px] uppercase tracking-wide text-muted">{label}</div>
      <div className="text-sm font-semibold tabular-nums">{value}</div>
      {sub && <div className="text-[11px] text-muted">{sub}</div>}
    </div>
  );
}
