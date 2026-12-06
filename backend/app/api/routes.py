"""REST API (all routes are mounted under /api)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from app.core import db
from app.core.config import settings
from app.core.schemas import (GentrificationWeightsIn, JobRef, JobStatus, PolicyIn, PolicyOut, RunRequest,
                              ScenarioIn, SimulationParams, policy_type_catalogue)
from app.reports.export import to_csv, to_pdf
from app.sim import analytics
from app.sim.citydata import load_city, read_geojson, zones_geojson
from app.sim.gentrification import GentrificationWeights
from app.sim.metrics import catalogue
from app.sim.model import SimParams
from app.sim.policies import PolicyValidationError, normalize_params, overlapping_zones, validate_geometry
from app.sim.runner import CapacityError, JobStateError, manager

router = APIRouter(prefix="/api")
JOB_ID = Query(None, min_length=4, max_length=32, pattern=r"^[a-f0-9]+$")


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": code, "message": message})


# ======================================================================= health / data
@router.get("/health")
def health() -> dict:
    city = load_city()
    return {"status": "ok", "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "zones_loaded": city.n, "active_jobs": manager.active_count(), "version": "1.0.0"}


@router.get("/data/status")
def data_status() -> dict:
    from pathlib import Path
    p = Path(settings.data_dir) / "provenance.json"
    if not p.exists():
        raise _err(503, "data_unavailable", "processed data not found; run the data pipeline")
    return json.loads(p.read_text())


# ======================================================================= geospatial
@router.get("/geospatial/zones")
def geo_zones() -> JSONResponse:
    return JSONResponse(zones_geojson(), headers={"Cache-Control": "public, max-age=3600"})


LAYERS = {
    "zones": {"label": "Simulation zones (2020 NTAs)", "type": "fill", "source": "/api/geospatial/zones",
              "data_type": "observed geography"},
    "existing_zoning": {"label": "Existing zoning (dominant district class, PLUTO)", "type": "fill",
                        "property": "dominant_zoning", "source": "/api/geospatial/zones", "data_type": "observed"},
    "population_density": {"label": "Population density (ACS 2019–2023)", "type": "fill",
                           "property": "pop_density_km2", "source": "/api/geospatial/zones", "data_type": "observed"},
    "housing_prices": {"label": "Median gross rent (ACS) / simulated rent", "type": "fill", "property": "median_rent",
                       "source": "/api/geospatial/zones", "data_type": "observed → simulated"},
    "transit_access": {"label": "Population within 800 m of subway", "type": "fill", "property": "pct_pop_near_station",
                       "source": "/api/geospatial/zones", "data_type": "derived from observations"},
    "traffic": {"label": "Simulated traffic intensity (v/c)", "type": "fill", "property": "congestion",
                "source": "/api/geospatial/zone-metrics", "data_type": "simulated"},
    "gentrification": {"label": "Estimated gentrification risk", "type": "fill", "property": "gentrification_risk",
                       "source": "/api/geospatial/zone-metrics", "data_type": "simulated"},
    "proposed_zoning": {"label": "Proposed interventions", "type": "fill", "source": "/api/policies",
                        "data_type": "user input"},
    "stations": {"label": "Subway stations (MTA GTFS)", "type": "circle", "source": "/api/geospatial/layers/stations",
                 "data_type": "observed"},
    "subway_lines": {"label": "Subway lines (MTA GTFS shapes)", "type": "line",
                     "source": "/api/geospatial/layers/subway_lines", "data_type": "observed"},
}


@router.get("/geospatial/layers")
def geo_layers() -> dict:
    return {"layers": LAYERS}


@router.get("/geospatial/layers/{name}")
def geo_layer(name: Literal["stations", "subway_lines"]) -> JSONResponse:
    return JSONResponse(read_geojson(f"{name}.geojson"), headers={"Cache-Control": "public, max-age=3600"})


@router.get("/geospatial/zone-metrics")
def zone_metrics(job_id: str | None = JOB_ID, year: int | None = Query(None, ge=0, le=10)) -> dict:
    jid, res = _results(job_id)
    zones = res["zones"]
    idx = len(zones) - 1 if year is None else min(year, len(zones) - 1)
    return {"job_id": jid, "year": zones[idx][0]["year"], "zones": zones[idx]}


# ======================================================================= policies
def _validate_policy(p: PolicyIn) -> list[str]:
    try:
        params = normalize_params(p.type, p.params)
        if not p.geometry and not p.zone_ids:
            raise PolicyValidationError("provide a geometry (drawn on the map) or zone_ids")
        geom = validate_geometry(p.geometry, p.type) if p.geometry else None
        city = load_city()
        ov = overlapping_zones(geom, city.geoms_metric, p.zone_ids, city.zone_index)
        p.params = params
        return [city.zones.at[o.index, "zone_id"] for o in ov]
    except PolicyValidationError as exc:
        raise _err(422, "invalid_policy", str(exc)) from None


@router.get("/policies/types")
def policy_types() -> dict:
    return {"types": policy_type_catalogue()}


@router.post("/policies", status_code=201, response_model=PolicyOut)
def create_policy(p: PolicyIn) -> dict:
    zones = _validate_policy(p)
    out = db.insert_policy(p.name, p.type, p.geometry, p.zone_ids, p.params)
    return {**out, "affected_zones": zones}


@router.get("/policies", response_model=list[PolicyOut])
def get_policies() -> list[dict]:
    return db.list_policies()


@router.delete("/policies/{policy_id}", status_code=204)
def remove_policy(policy_id: str) -> Response:
    if not policy_id.isalnum() or len(policy_id) > 32 or not db.delete_policy(policy_id):
        raise _err(404, "not_found", "policy not found")
    return Response(status_code=204)


def _policies_for(ids: list[str]) -> list[dict]:
    out = []
    for pid in ids:
        p = db.get_policy(pid) if pid.isalnum() else None
        if not p:
            raise _err(404, "not_found", f"policy {pid} not found")
        out.append({"name": p["name"], "type": p["type"], "geometry": p["geometry"], "zone_ids": p["zone_ids"],
                    "params": p["params"]})
    return out


# ======================================================================= simulation
def _submit(params: SimulationParams, policy_ids: list[str], label: str, scenario_id: str | None):
    pols = _policies_for(policy_ids)
    try:
        return manager.submit(SimParams(**params.model_dump()), pols, label, scenario_id)
    except CapacityError as exc:
        raise _err(429, "capacity_exceeded", str(exc)) from None


@router.post("/simulation/run", status_code=202, response_model=JobStatus)
def run_simulation(req: RunRequest) -> dict:
    return _submit(req.params, req.policy_ids, req.label, req.scenario_id).status_dict()


def _job_action(ref: JobRef, action) -> dict:
    try:
        return action(ref.job_id).status_dict()
    except KeyError:
        raise _err(404, "not_found", "job not found") from None
    except JobStateError as exc:
        raise _err(409, "invalid_state", str(exc)) from None


@router.post("/simulation/pause", response_model=JobStatus)
def pause(ref: JobRef) -> dict:
    return _job_action(ref, manager.pause)


@router.post("/simulation/resume", response_model=JobStatus)
def resume(ref: JobRef) -> dict:
    return _job_action(ref, manager.resume)


@router.post("/simulation/reset", response_model=JobStatus)
def reset(ref: JobRef) -> dict:
    return _job_action(ref, manager.reset)


@router.get("/simulation/status")
def status(job_id: str | None = JOB_ID) -> dict:
    if job_id is None:
        return {"jobs": manager.list(), "latest_job_id": manager.latest_job_id}
    job = manager.get(job_id)
    if job:
        return job.status_dict()
    run = db.get_run(job_id)
    if not run:
        raise _err(404, "not_found", "job not found")
    return {"job_id": job_id, "label": run["label"], "status": run["status"], "progress": 1.0,
            "year": run["params"]["years"], "years": run["params"]["years"], "stage": run["status"],
            "created_at": run["created_at"], "finished_at": run["finished_at"], "error": run["error"],
            "scenario_id": run["scenario_id"], "n_households": run["params"]["n_households"]}


@router.get("/simulation/runs")
def runs() -> dict:
    return {"runs": db.list_runs()}


def _latest_completed() -> str | None:
    for r in db.list_runs(100):
        if r["status"] == "completed":
            return r["job_id"]
    return None


def _results(job_id: str | None) -> tuple[str, dict]:
    jid = job_id or _latest_completed()
    if not jid:
        raise _err(404, "no_results", "no completed simulation yet — run one first")
    res = manager.results(jid)
    if res is None:
        job = manager.get(jid)
        if job and job.status in ("queued", "running", "paused"):
            raise _err(409, "not_ready", f"simulation is {job.status}")
        raise _err(404, "no_results", "results not found for this job")
    return jid, res


def _meta(jid: str) -> dict:
    run = db.get_run(jid) or {}
    return {"job_id": jid, "label": run.get("label"), "scenario_id": run.get("scenario_id"),
            "finished_at": run.get("finished_at")}


@router.get("/simulation/results")
def results(job_id: str | None = JOB_ID, include_zones: bool = False) -> dict:
    jid, res = _results(job_id)
    out = {k: v for k, v in res.items() if include_zones or k != "zones"}
    return {"meta": _meta(jid), **out}


# ======================================================================= analytics
@router.get("/analytics/metrics")
def metric_definitions() -> dict:
    return catalogue()


@router.get("/analytics/overview")
def analytics_overview(job_id: str | None = JOB_ID) -> dict:
    jid, res = _results(job_id)
    return analytics.overview(res, _meta(jid))


@router.get("/analytics/housing")
def analytics_housing(job_id: str | None = JOB_ID) -> dict:
    jid, res = _results(job_id)
    return {"meta": _meta(jid), **analytics.housing(res), "population": analytics.population(res),
            "economy": analytics.economy(res)}


@router.get("/analytics/transport")
def analytics_transport(job_id: str | None = JOB_ID) -> dict:
    jid, res = _results(job_id)
    return {"meta": _meta(jid), **analytics.transport(res)}


@router.get("/analytics/gentrification")
def analytics_gentrification(job_id: str | None = JOB_ID, year: int | None = Query(None, ge=0, le=10),
                             rent_growth: float | None = Query(None, ge=0, le=1),
                             value_growth: float | None = Query(None, ge=0, le=1),
                             income_change: float | None = Query(None, ge=0, le=1),
                             affordability_loss: float | None = Query(None, ge=0, le=1),
                             displacement: float | None = Query(None, ge=0, le=1),
                             composition_change: float | None = Query(None, ge=0, le=1)) -> dict:
    jid, res = _results(job_id)
    given = {k: v for k, v in dict(rent_growth=rent_growth, value_growth=value_growth, income_change=income_change,
                                     affordability_loss=affordability_loss, displacement=displacement,
                                     composition_change=composition_change).items() if v is not None}
    weights = GentrificationWeights(**GentrificationWeightsIn(**given).model_dump()) if given else None
    return {"meta": _meta(jid), **analytics.gentrification(res, weights, year)}


# ======================================================================= scenarios
@router.post("/scenarios", status_code=201)
def create_scenario(s: ScenarioIn) -> dict:
    _policies_for(s.policy_ids)  # validate ids exist
    sc = db.insert_scenario(s.name, s.description, s.params.model_dump(), s.policy_ids)
    if s.run:
        job = _submit(s.params, s.policy_ids, s.name, sc["id"])
        db.set_scenario_job(sc["id"], job.job_id)
        sc = db.get_scenario(sc["id"])
    return sc


@router.get("/scenarios")
def list_scenarios() -> dict:
    out = []
    for sc in db.list_scenarios():
        st = None
        if sc["job_id"]:
            job = manager.get(sc["job_id"])
            st = job.status if job else (db.get_run(sc["job_id"]) or {}).get("status")
        out.append({**sc, "status": st})
    return {"scenarios": out}


def _resolve(ref: str) -> str:
    sc = db.get_scenario(ref)
    if sc:
        if not sc["job_id"]:
            raise _err(409, "not_ready", f"scenario {ref} has not been run")
        return sc["job_id"]
    return ref


@router.get("/scenarios/compare")
def compare(baseline: str = Query(..., min_length=4, max_length=32, pattern=r"^[a-f0-9]+$"),
            intervention: str = Query(..., min_length=4, max_length=32, pattern=r"^[a-f0-9]+$")) -> dict:
    ja, jb = _resolve(baseline), _resolve(intervention)
    _, ra = _results(ja)
    _, rb = _results(jb)
    return analytics.compare(ra, rb, _meta(ja), _meta(jb))


# ======================================================================= reports
@router.get("/reports/export")
def export(job_id: str | None = JOB_ID, format: Literal["csv", "pdf"] = "csv",
           compare_to: str | None = JOB_ID) -> Response:
    jid, res = _results(job_id)
    cmp = None
    if compare_to:
        cid = _resolve(compare_to)
        _, rc = _results(cid)
        cmp = analytics.compare(rc, res, _meta(cid), _meta(jid))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    fname = f"simcity-ai-{jid}-{stamp}.{format}"  # server-generated, no user path components
    if format == "csv":
        return Response(to_csv(res, cmp), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return Response(to_pdf(res, _meta(jid), cmp), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})
