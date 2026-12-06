"""Analytics computed from simulation outputs (never from hard-coded values)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.config import settings

from .gentrification import GentrificationWeights, city_trend, describe, zone_gentrification
from .metrics import METRICS

KPI_KEYS = ["population", "avg_rent", "affordability_index", "congestion_index", "gentrification_risk_mean",
            "business_count", "employment", "vacancy_rate", "displacement_rate", "avg_commute_min"]


def _series(results: dict, keys: list[str]) -> list[dict]:
    return [{k: row.get(k) for k in ["year", *keys]} for row in results["yearly"]]


def _change(results: dict, key: str) -> dict:
    y = results["yearly"]
    a, b = y[0].get(key), y[-1].get(key)
    rel = (b / a - 1) if isinstance(a, (int, float)) and a not in (0, None) and b is not None else None
    return {"start": a, "end": b, "abs_change": (b - a) if a is not None and b is not None else None, "rel_change": rel}


@lru_cache(maxsize=1)
def observed_history() -> dict:
    """Observed historical series used alongside simulated trends (clearly labelled observed)."""
    d = Path(settings.data_dir)
    out: dict = {"rent": [], "population": []}
    rh = d / "zone_rent_history.csv"
    za = d / "zone_attributes.csv"
    if rh.exists() and za.exists():
        r = pd.read_csv(rh)
        w = pd.read_csv(za)[["zone_id", "renter_occupied"]].rename(columns={"zone_id": "nta2020"})
        r = r.merge(w, on="nta2020")
        g = r.groupby("year").apply(lambda x: np.average(x.zori, weights=x.renter_occupied.clip(lower=1)),
                                    include_groups=False)
        out["rent"] = [{"year": int(y), "zori_citywide": round(float(v), 1)} for y, v in g.items()]
    bp = d / "borough_population.csv"
    if bp.exists():
        p = pd.read_csv(bp)
        p = p.drop_duplicates(["county", "year"], keep="last").groupby("year")["population"].sum()
        out["population"] = [{"year": int(y), "population": int(v)} for y, v in p.items()]
    out["label"] = "Observed: Zillow ZORI (renter-weighted citywide mean) and Census PEP population estimates"
    return out


def overview(results: dict, meta: dict | None = None) -> dict:
    last = results["yearly"][-1]
    kpis = {k: {"value": last.get(k), **_change(results, k), "unit": METRICS.get(k, {}).get("unit"),
                "label": METRICS.get(k, {}).get("label", k), "type": "simulated estimate"} for k in KPI_KEYS}
    return {"meta": meta or {}, "year": last["year"], "kpis": kpis,
            "series": _series(results, KPI_KEYS + ["housing_units", "share_cost_burdened"]),
            "observed_history": observed_history(),
            "policies_applied": results.get("policies_applied", []),
            "agents": {k: last.get(k) for k in ("household_agents", "worker_agents", "business_agents")},
            "unit_weight": results.get("unit_weight")}


def _zone_frame(results: dict, year: int | None = None) -> pd.DataFrame:
    zones = results["zones"]
    idx = len(zones) - 1 if year is None else max(0, min(int(year), len(zones) - 1))
    return pd.DataFrame(zones[idx])


def housing(results: dict) -> dict:
    keys = ["avg_rent", "median_rent", "avg_home_value", "housing_units", "vacant_units", "vacancy_rate",
            "units_under_construction", "affordable_units", "share_cost_burdened", "share_severely_burdened",
            "median_burden", "affordability_index"]
    z0, z1 = _zone_frame(results, 0), _zone_frame(results)
    m = z1.merge(z0[["zone_id", "rent", "units"]], on="zone_id", suffixes=("", "_start"))
    m = m[m.rent.notna() & m.rent_start.notna()]
    m["rent_change"] = m.rent / m.rent_start - 1
    m["units_added"] = m.units - m.units_start
    top = m.sort_values("rent_change", ascending=False)
    cols = ["zone_id", "rent_start", "rent", "rent_change", "units_added", "vacancy_rate"]
    return {"series": _series(results, keys), "changes": {k: _change(results, k) for k in keys},
            "top_rent_increase": top.head(10)[cols].round(4).to_dict(orient="records"),
            "top_units_added": m.sort_values("units_added", ascending=False).head(10)[cols].round(4).to_dict(orient="records"),
            "income_brackets": results.get("income_brackets"),
            "income_distribution": [{"year": r["year"], "shares": r.get("income_distribution")} for r in results["yearly"]]}


def population(results: dict) -> dict:
    keys = ["population", "households", "population_density_km2", "mean_household_size", "median_income",
            "relocation_rate", "in_migrants", "out_migrants", "unmet_inmigration", "displaced_households"]
    return {"series": _series(results, keys), "changes": {k: _change(results, k) for k in keys},
            "income_brackets": results.get("income_brackets"),
            "income_distribution": [{"year": r["year"], "shares": r.get("income_distribution")} for r in results["yearly"]]}


def transport(results: dict) -> dict:
    keys = ["traffic_demand_vkm", "car_trips_daily", "congestion_index", "avg_commute_km", "avg_commute_min",
            "mode_share_transit", "mode_share_car", "mode_share_walk", "transit_access_share"]
    z1 = _zone_frame(results)
    obs_path = Path(settings.data_dir) / "traffic_by_zone.csv"
    reference = None
    if obs_path.exists():
        obs = pd.read_csv(obs_path).rename(columns={"nta2020": "zone_id"})
        z0 = _zone_frame(results, 0)[["zone_id", "traffic_volume"]]
        j = obs.merge(z0, on="zone_id")
        j = j[j.traffic_volume > 0]
        if len(j) > 5:
            rho = float(j[["observed_avg_vol_15min", "traffic_volume"]].corr(method="spearman").iloc[0, 1])
            reference = {"zones_compared": int(len(j)), "spearman_rho_start_year": round(rho, 3),
                         "note": "Observed NYC DOT counts (2018+) vs simulated start-year commute traffic per zone. "
                                 "Rank correlation only: simulated volumes are commute trips, counts are all traffic."}
    return {"series": _series(results, keys), "changes": {k: _change(results, k) for k in keys},
            "most_congested": z1.sort_values("congestion", ascending=False).head(10)[
                ["zone_id", "congestion", "traffic_volume", "mean_commute_min", "transit_access"]].round(4).to_dict(orient="records"),
            "observed_reference": reference}


def economy(results: dict) -> dict:
    keys = ["business_count", "business_openings", "business_closures", "employment", "unemployment_rate", "economic_activity"]
    return {"series": _series(results, keys), "changes": {k: _change(results, k) for k in keys}}


def gentrification(results: dict, weights: GentrificationWeights | None = None, year: int | None = None) -> dict:
    zones = results["zones"]
    idx = len(zones) - 1 if year is None else max(0, min(int(year), len(zones) - 1))
    base = zones[0]
    rows = zones[idx]
    if weights is not None and idx > 0:
        ct = city_trend(base, rows)
        bmap = {r["zone_id"]: r for r in base}
        rows = [{**r, **zone_gentrification(bmap[r["zone_id"]], r, weights, ct)} for r in rows]
    comps = [c for c in rows[0] if c.startswith("gc_")]
    res = [r for r in rows if r.get("households")]
    levels = {lvl: sum(1 for r in res if r["gentrification_level"] == lvl) for lvl in ("low", "moderate", "high")}
    keep = ["zone_id", "gentrification_risk", "gentrification_level", *comps, "displacement_rate", "rent_growth"]
    top = sorted(res, key=lambda r: -r["gentrification_risk"])[:15]
    return {"year": rows[0]["year"], "method": describe(),
            "weights": (weights or GentrificationWeights()).normalised(), "levels": levels,
            "mean_risk": float(np.mean([r["gentrification_risk"] for r in res])) if res else 0.0,
            "series": _series(results, ["gentrification_risk_mean", "high_risk_zones", "displacement_rate",
                                        "share_cost_burdened"]),
            "top_zones": [{k: r.get(k) for k in keep} for r in top],
            "zones": [{k: r.get(k) for k in keep} for r in rows]}


COMPARE_KEYS = ["population", "avg_rent", "median_rent", "avg_home_value", "housing_units", "vacancy_rate",
                "affordable_units", "share_cost_burdened", "affordability_index", "displacement_rate",
                "relocation_rate", "congestion_index", "traffic_demand_vkm", "avg_commute_min", "avg_commute_km",
                "mode_share_transit", "transit_access_share", "business_count", "employment", "economic_activity",
                "gentrification_risk_mean", "high_risk_zones"]
ZONE_COMPARE_KEYS = ["rent", "units", "households", "transit_access", "congestion", "mean_commute_min",
                     "gentrification_risk", "employment", "businesses", "displacement_rate"]


def compare(a: dict, b: dict, meta_a: dict, meta_b: dict) -> dict:
    ya, yb = a["yearly"], b["yearly"]
    n = min(len(ya), len(yb))
    series = []
    for i in range(n):
        row = {"year": ya[i]["year"]}
        for k in COMPARE_KEYS:
            va, vb = ya[i].get(k), yb[i].get(k)
            row[f"{k}_baseline"], row[f"{k}_intervention"] = va, vb
            row[f"{k}_diff"] = (vb - va) if va is not None and vb is not None else None
        series.append(row)
    final = {}
    for k in COMPARE_KEYS:
        va, vb = ya[n - 1].get(k), yb[n - 1].get(k)
        final[k] = {"baseline": va, "intervention": vb,
                    "diff": (vb - va) if va is not None and vb is not None else None,
                    "rel_diff": (vb / va - 1) if va not in (None, 0) and vb is not None else None,
                    "label": METRICS.get(k, {}).get("label", k), "unit": METRICS.get(k, {}).get("unit")}
    za = {r["zone_id"]: r for r in a["zones"][n - 1]}
    zb = {r["zone_id"]: r for r in b["zones"][n - 1]}
    zone_diffs = []
    for zid in sorted(za):
        d = {"zone_id": zid}
        for k in ZONE_COMPARE_KEYS:
            va, vb = za[zid].get(k), zb.get(zid, {}).get(k)
            d[k] = (vb - va) if va is not None and vb is not None else None
        zone_diffs.append(d)
    same_start = (a["params"]["seed"] == b["params"]["seed"] and a["params"]["n_households"] == b["params"]["n_households"]
                  and abs((ya[0].get("population") or 0) - (yb[0].get("population") or 0)) < 1e-6)
    return {"baseline": meta_a, "intervention": meta_b, "years_compared": n - 1,
            "identical_starting_conditions": bool(same_start), "final": final, "series": series,
            "zone_differences": zone_diffs,
            "note": "Differences are intervention − baseline for identical seeds and inputs; they are modelled "
                    "scenario differences, not forecasts."}
