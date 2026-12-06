"""Background simulation jobs: run / pause / resume / reset with progress tracking.

Simulations run in a bounded thread pool so the FastAPI event loop is never
blocked. Pausing takes effect between simulated years.
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from app.core import db
from app.core.config import settings

from .model import SimCityModel, SimParams

log = logging.getLogger("simcity.runner")


class CapacityError(RuntimeError):
    pass


class JobStateError(RuntimeError):
    pass


@dataclass
class Job:
    job_id: str
    label: str
    params: SimParams
    policies: list[dict]
    scenario_id: str | None = None
    status: str = "queued"
    progress: float = 0.0
    year: int = 0
    stage: str = "queued"
    created_at: str = field(default_factory=db.now)
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    results: dict | None = None
    pause_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def status_dict(self) -> dict:
        return {"job_id": self.job_id, "label": self.label, "status": self.status, "progress": round(self.progress, 4),
                "year": self.year, "years": self.params.years, "stage": self.stage, "created_at": self.created_at,
                "started_at": self.started_at, "finished_at": self.finished_at, "error": self.error,
                "scenario_id": self.scenario_id, "n_households": self.params.n_households}


class JobManager:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=settings.max_concurrent_jobs, thread_name_prefix="sim")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.latest_job_id: str | None = None

    # ------------------------------------------------------------------ public API
    def active_count(self) -> int:
        return sum(1 for j in self._jobs.values() if j.status in ("queued", "running", "paused"))

    def submit(self, params: SimParams, policies: list[dict], label: str, scenario_id: str | None = None) -> Job:
        with self._lock:
            if self.active_count() >= settings.max_concurrent_jobs + settings.max_queued_jobs:
                raise CapacityError("too many simulations queued or running; try again shortly")
            job = Job(db.new_id(), label, params, policies, scenario_id)
            self._jobs[job.job_id] = job
            self.latest_job_id = job.job_id
        db.upsert_run(job.job_id, scenario_id=scenario_id, label=label, status="queued",
                      params=params.to_dict(), policies=policies)
        self._pool.submit(self._run, job)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def pause(self, job_id: str) -> Job:
        job = self._require(job_id)
        if job.status not in ("running", "queued"):
            raise JobStateError(f"cannot pause a job that is {job.status}")
        job.pause_event.set()
        job.status = "paused"
        return job

    def resume(self, job_id: str) -> Job:
        job = self._require(job_id)
        if job.status != "paused":
            raise JobStateError(f"cannot resume a job that is {job.status}")
        job.pause_event.clear()
        job.status = "running" if job.started_at else "queued"
        return job

    def reset(self, job_id: str) -> Job:
        job = self._require(job_id)
        job.cancel_event.set()
        job.pause_event.clear()
        if job.status in ("queued", "running", "paused"):
            job.status = "cancelled"
            job.stage = "reset"
        job.results = None
        db.delete_run(job_id)
        return job

    def list(self) -> list[dict]:
        return [j.status_dict() for j in sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)]

    def results(self, job_id: str) -> dict | None:
        job = self._jobs.get(job_id)
        if job and job.results is not None:
            return job.results
        run = db.get_run(job_id)
        return run["results"] if run else None

    # ------------------------------------------------------------------ internals
    def _require(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError(job_id)
        return job

    def _wait_if_paused(self, job: Job) -> bool:
        while job.pause_event.is_set() and not job.cancel_event.is_set():
            job.cancel_event.wait(0.2)  # sleep while paused, wake early on reset
        return not job.cancel_event.is_set()

    def _run(self, job: Job) -> None:
        if not self._wait_if_paused(job):
            return
        if job.cancel_event.is_set():
            return
        job.status, job.started_at, job.stage = "running", db.now(), "initialising agents"
        try:
            years = job.params.years

            def cb(year: int, frac: float, stage: str) -> None:
                job.stage = stage
                job.progress = min(0.99, 0.05 + 0.95 * ((year - 1) + frac) / years)

            model = SimCityModel(job.params, job.policies, progress_cb=cb)
            job.progress = 0.05
            for _ in range(years):
                if not self._wait_if_paused(job):
                    return
                job.status = "running"
                model.step()
                job.year = model.year
            if job.cancel_event.is_set():
                return
            job.results = model.results()
            job.progress, job.stage, job.status, job.finished_at = 1.0, "completed", "completed", db.now()
            db.upsert_run(job.job_id, scenario_id=job.scenario_id, label=job.label, status="completed",
                          params=job.params.to_dict(), policies=job.policies, results=job.results, finished=True)
        except Exception as exc:  # recorded for the user without a stack trace
            log.exception("simulation %s failed", job.job_id)
            job.status, job.stage, job.finished_at = "failed", "failed", db.now()
            job.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            db.upsert_run(job.job_id, scenario_id=job.scenario_id, label=job.label, status="failed",
                          params=job.params.to_dict(), policies=job.policies, error=job.error, finished=True)


manager = JobManager()
