import { NavLink, Outlet } from "react-router-dom";
import { BarChart3, Database, FileText, GitCompare, LayoutDashboard, Map, Play, SlidersHorizontal } from "lucide-react";
import { Badge, Progress } from "@/components/ui";
import { useApp } from "@/lib/store";
import { useApi } from "@/lib/hooks";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/map", label: "City Map", icon: Map },
  { to: "/simulation", label: "Simulation", icon: SlidersHorizontal },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/scenarios", label: "Scenarios", icon: GitCompare },
  { to: "/data", label: "Data Sources", icon: Database },
  { to: "/reports", label: "Reports", icon: FileText },
];

export function Layout() {
  const { activeJob, resultsJobId } = useApp();
  const health = useApi<{ status: string; zones_loaded: number }>("/api/health");
  const running = activeJob && ["queued", "running", "paused"].includes(activeJob.status);
  return (
    <div className="flex h-full min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r border-line bg-sidebar md:flex">
        <div className="flex items-center gap-2 px-4 py-4">
          <svg viewBox="0 0 32 32" className="h-7 w-7" aria-hidden>
            <rect width="32" height="32" rx="6" fill="#151F30" />
            <path d="M7 24V13l5-3v14M14 24V8l6-3v19M22 24v-9l4-2v11" stroke="#06B6D4" strokeWidth="2" fill="none" />
          </svg>
          <div>
            <div className="text-sm font-semibold leading-tight">SimCity AI</div>
            <div className="text-[10px] uppercase tracking-wider text-muted">Urban planning intelligence</div>
          </div>
        </div>
        <nav className="flex-1 space-y-0.5 px-2" aria-label="Main">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors",
                  isActive ? "bg-elevated text-fg" : "text-muted hover:bg-elevated/60 hover:text-fg",
                )
              }
            >
              <Icon className="h-4 w-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-line p-4 text-[11px] text-muted">
          <div className="flex items-center gap-1.5">
            <span className={cn("h-1.5 w-1.5 rounded-full", health.data ? "bg-success" : health.error ? "bg-danger" : "bg-warning")} />
            {health.data ? `API online · ${health.data.zones_loaded} zones` : health.error ? "API unreachable" : "Connecting…"}
          </div>
          <div className="mt-1">New York City · 2020 NTAs</div>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-12 items-center gap-4 border-b border-line bg-bg/90 px-4 backdrop-blur md:px-6">
          <nav className="flex gap-1 overflow-x-auto md:hidden" aria-label="Main mobile">
            {NAV.map(({ to, icon: Icon, label }) => (
              <NavLink key={to} to={to} end={to === "/"} aria-label={label} className={({ isActive }) => cn("rounded p-1.5", isActive ? "bg-elevated text-fg" : "text-muted")}>
                <Icon className="h-4 w-4" />
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-xs text-muted">
            {running && activeJob ? (
              <div className="flex items-center gap-2" aria-live="polite">
                <Play className="h-3.5 w-3.5 text-accent" />
                <span className="hidden sm:inline">
                  {activeJob.label} · {activeJob.status} · year {activeJob.year}/{activeJob.years}
                </span>
                <Progress value={activeJob.progress} className="w-28" />
              </div>
            ) : resultsJobId ? (
              <span>
                Showing results of run <span className="font-mono text-fg">{resultsJobId}</span>
              </span>
            ) : (
              <span>No simulation results yet</span>
            )}
            <Badge variant="warning">Modelled scenarios — not forecasts</Badge>
          </div>
        </header>
        <main className="min-w-0 flex-1 p-4 md:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
