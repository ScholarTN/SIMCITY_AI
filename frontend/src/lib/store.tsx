import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { get, type JobStatus } from "./api";

interface AppState {
  /** job currently being followed by the control panel */
  activeJob: JobStatus | null;
  setActiveJobId: (id: string | null) => void;
  /** most recently completed job — drives dashboards by default */
  resultsJobId: string | null;
  setResultsJobId: (id: string | null) => void;
  /** policies selected (by id) for the next simulation run */
  selectedPolicyIds: string[];
  togglePolicy: (id: string) => void;
  setSelectedPolicyIds: (ids: string[]) => void;
  /** increments whenever a job completes so pages can refresh */
  completedTick: number;
}

const Ctx = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<JobStatus | null>(null);
  const [resultsJobId, setResultsJobId] = useState<string | null>(null);
  const [selectedPolicyIds, setSelectedPolicyIds] = useState<string[]>([]);
  const [completedTick, setCompletedTick] = useState(0);
  const lastStatus = useRef<string | null>(null);

  // initialise from the backend: latest completed run
  useEffect(() => {
    get<{ runs: { job_id: string; status: string }[] }>("/api/simulation/runs")
      .then((r) => {
        const done = r.runs.find((x) => x.status === "completed");
        if (done) setResultsJobId((cur) => cur ?? done.job_id);
      })
      .catch(() => undefined);
  }, []);

  // poll the active job until it settles
  useEffect(() => {
    if (!activeJobId) {
      setActiveJob(null);
      return;
    }
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const s = await get<JobStatus>(`/api/simulation/status?job_id=${activeJobId}`);
        if (stop) return;
        setActiveJob(s);
        if (s.status === "completed" && lastStatus.current !== "completed") {
          setResultsJobId(s.job_id);
          setCompletedTick((t) => t + 1);
        }
        lastStatus.current = s.status;
        if (["queued", "running", "paused"].includes(s.status)) timer = setTimeout(poll, 700);
      } catch {
        if (!stop) timer = setTimeout(poll, 2000);
      }
    };
    lastStatus.current = null;
    poll();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [activeJobId]);

  const togglePolicy = useCallback(
    (id: string) => setSelectedPolicyIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id])),
    [],
  );

  const value = useMemo(
    () => ({
      activeJob,
      setActiveJobId: (id: string | null) => {
        setActiveJobId(id);
        if (!id) setActiveJob(null);
      },
      resultsJobId,
      setResultsJobId,
      selectedPolicyIds,
      togglePolicy,
      setSelectedPolicyIds,
      completedTick,
    }),
    [activeJob, resultsJobId, selectedPolicyIds, togglePolicy, completedTick],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp must be used inside AppProvider");
  return v;
}
