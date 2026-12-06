"""Model validation for SimCity AI.

Run from backend/:  PYTHONPATH=. python -m validation.validate [--seeds 20] [--agents 2000]

Writes docs/model_validation.md and docs/validation_results.json.

Design (no leakage):
  * The simulation is initialised ONLY from data describing the city up to 2023
    (ACS 2019-2023, PLUTO, GTFS). Zillow ZORI, Census PEP 2024 and later values are
    never read by the model, so they can serve as held-out observations.
  * Rent drift parameter:
        calibration window  2015-2019  -> estimate the citywide annual rent drift
        validation window   2022-2023  -> choose between candidate drift values
        test window         2024-2025  -> evaluate the full agent-based model
    (2020-2021 are excluded from calibration because of the COVID-19 rent shock.)
  * Zone-level rent growth, borough population growth, traffic intensity and
    development locations are compared with observations the model never saw.
  * Monte Carlo over seeds gives confidence intervals; one-at-a-time sensitivity
    analysis shows which assumptions drive the outputs.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from app.core.config import settings
from app.sim.citydata import load_city
from app.sim.model import SimCityModel, SimParams

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
DATA = Path(settings.data_dir)
BASE_YEAR = 2023


# ----------------------------------------------------------------------------- metrics
def err_metrics(obs, pred) -> dict:
    obs = np.asarray(obs, float)
    pred = np.asarray(pred, float)
    m = np.isfinite(obs) & np.isfinite(pred)
    obs, pred = obs[m], pred[m]
    e = pred - obs
    ss_res = float(np.sum(e ** 2))
    ss_tot = float(np.sum((obs - obs.mean()) ** 2))
    out = {
        "n": int(m.sum()),
        "mae": float(np.mean(np.abs(e))),
        "rmse": float(np.sqrt(np.mean(e ** 2))),
        "r2": float(1 - ss_res / ss_tot) if ss_tot > 0 else None,
        "bias": float(np.mean(e)),
    }
    if len(obs) > 2 and np.std(pred) > 0:
        out["spearman"] = float(stats.spearmanr(obs, pred).statistic)
        out["pearson"] = float(stats.pearsonr(obs, pred).statistic)
    return out


def mape(obs, pred) -> float:
    obs = np.asarray(obs, float)
    pred = np.asarray(pred, float)
    return float(np.mean(np.abs((pred - obs) / obs)))


def ci95(x) -> dict:
    x = np.asarray(x, float)
    n = len(x)
    mean = float(x.mean())
    sd = float(x.std(ddof=1)) if n > 1 else 0.0
    half = float(stats.t.ppf(0.975, n - 1) * sd / math.sqrt(n)) if n > 1 else 0.0
    return {"mean": mean, "sd": sd, "n": n, "ci95_mean": [mean - half, mean + half],
            "p2.5": float(np.percentile(x, 2.5)), "p97.5": float(np.percentile(x, 97.5))}


# ----------------------------------------------------------------------------- data
def load_observations() -> dict:
    zones = load_city().zones
    rent = pd.read_csv(DATA / "zone_rent_history.csv")
    piv = rent.pivot(index="nta2020", columns="year", values="zori")
    weights = zones.set_index("zone_id")["renter_occupied"].clip(lower=1)

    def city_index(year: int) -> float:
        s = piv[year].dropna()
        w = weights.reindex(s.index).fillna(1)
        return float(np.average(s, weights=w))

    # citywide growth computed on a constant panel of zones to avoid composition drift
    def city_growth(y0: int, y1: int) -> float:
        s = piv[[y0, y1]].dropna()
        w = weights.reindex(s.index).fillna(1)
        return float(np.average(s[y1] / s[y0] - 1, weights=w))

    pop = pd.read_csv(DATA / "borough_population.csv", dtype={"county": str})
    pop = pop.sort_values("vintage").drop_duplicates(["county", "year"], keep="last")
    traffic = pd.read_csv(DATA / "traffic_by_zone.csv")
    permits = pd.read_csv(DATA / "permits_by_zone.csv")
    return {"zones": zones, "rent_piv": piv, "city_index": city_index, "city_growth": city_growth,
            "pop": pop, "traffic": traffic, "permits": permits}


# ----------------------------------------------------------------------------- simulation helpers
def run_model(params: SimParams, policies=None) -> SimCityModel:
    m = SimCityModel(params, policies or [])
    m.run()
    return m


def zone_frame(m: SimCityModel, year: int) -> pd.DataFrame:
    return pd.DataFrame(m.zone_history[year]).set_index("zone_id")


# ----------------------------------------------------------------------------- 1. rent
def rent_validation(obs: dict, seeds: list[int], agents: int) -> dict:
    cg = obs["city_growth"]
    cal_years = [(y, y + 1) for y in range(2015, 2019)]           # 2015->16 ... 2018->19
    cal = [cg(a, b) for a, b in cal_years]
    drift_cal = float(np.mean(cal))

    # validation: candidate drift values judged on 2021->22 and 2022->23 citywide growth
    val_pairs = [(2021, 2022), (2022, 2023)]
    val_obs = [cg(a, b) for a, b in val_pairs]
    candidates = {"calibrated_2015_2019": drift_cal, "model_default": SimParams().rent_inflation,
                  "zero_drift": 0.0}
    val_scores = {k: float(np.mean([abs(v - o) for o in val_obs])) for k, v in candidates.items()}
    chosen = min(val_scores, key=val_scores.get)
    drift = candidates[chosen]

    # test: run the full ABM with the chosen drift and compare zone-level growth
    piv = obs["rent_piv"]
    test_years = [2024, 2025]
    sims = {y: [] for y in test_years}
    city_sim = {y: [] for y in test_years}
    for s in seeds:
        m = run_model(SimParams(n_households=agents, years=max(test_years) - BASE_YEAR, seed=s,
                                rent_inflation=drift))
        z0 = zone_frame(m, 0)
        dc = m.datacollector.get_model_vars_dataframe()
        for y in test_years:
            zy = zone_frame(m, y - BASE_YEAR)
            sims[y].append((zy["rent"] / z0["rent"] - 1).rename(s))
            city_sim[y].append(float(dc["avg_rent"].iloc[y - BASE_YEAR] / dc["avg_rent"].iloc[0] - 1))

    resid = obs["zones"].set_index("zone_id")
    results = {}
    for y in test_years:
        sim = pd.concat(sims[y], axis=1).mean(axis=1)
        o = (piv[y] / piv[BASE_YEAR] - 1).dropna()
        idx = o.index.intersection(sim.index[resid.loc[sim.index, "residential"].astype(bool)])
        o, p = o.loc[idx], sim.loc[idx]
        # naive baselines, built only from data available at the end of 2023
        uniform = pd.Series((1 + drift) ** (y - BASE_YEAR) - 1, index=idx)
        persist_g = (piv[2023] / piv[2022] - 1).reindex(idx)
        persistence = (1 + persist_g) ** (y - BASE_YEAR) - 1
        obs_city = cg(BASE_YEAR, y)
        results[str(y)] = {
            "horizon_years": y - BASE_YEAR,
            "zones_compared": int(len(idx)),
            "abm": err_metrics(o, p),
            "baseline_uniform_drift": err_metrics(o, uniform),
            "baseline_persistence": err_metrics(o, persistence),
            "citywide": {"observed_growth": obs_city,
                         "simulated_growth": ci95(city_sim[y]),
                         "abs_error": abs(float(np.mean(city_sim[y])) - obs_city)},
        }
    partial = None
    if 2026 in piv.columns:
        partial = {"note": "2026 ZORI is a partial-year average and is reported for information only",
                   "observed_growth_2023_2026": cg(2023, 2026)}
    return {"calibration": {"window": "2015-2019", "annual_growth": cal, "drift_estimate": drift_cal},
            "validation": {"window": "2021-2023", "observed": val_obs, "candidates": candidates,
                           "mean_abs_error": val_scores, "chosen": chosen, "chosen_value": drift},
            "test": results, "partial_2026": partial}


# ----------------------------------------------------------------------------- 2. population
def population_validation(obs: dict, seeds: list[int], agents: int) -> dict:
    pop = obs["pop"]
    zones = obs["zones"].set_index("zone_id")
    p = pop.pivot(index="borough", columns="year", values="population")
    obs_g = p[2024] / p[2023] - 1
    trend_g = (p[2019] / p[2015]) ** (1 / 4) - 1        # 2015-2019 trend (pre-COVID)
    sim = []
    for s in seeds:
        m = run_model(SimParams(n_households=agents, years=1, seed=s))
        z0, z1 = zone_frame(m, 0), zone_frame(m, 1)
        b = zones.loc[z0.index, "borough"]
        g = z1["population"].groupby(b).sum() / z0["population"].groupby(b).sum() - 1
        sim.append(g)
    sim_g = pd.concat(sim, axis=1).mean(axis=1)
    name_map = {"Bronx": "Bronx County", "Brooklyn": "Kings County", "Manhattan": "New York County",
                "Queens": "Queens County", "Staten Island": "Richmond County"}
    sim_g.index = [name_map.get(i, i) for i in sim_g.index]
    idx = obs_g.index.intersection(sim_g.index)
    lvl_obs = p.loc[idx, 2024]
    lvl_sim = p.loc[idx, 2023] * (1 + sim_g.loc[idx])
    lvl_trend = p.loc[idx, 2023] * (1 + trend_g.loc[idx])
    lvl_zero = p.loc[idx, 2023]
    city_obs = float(p[2024].sum() / p[2023].sum() - 1)
    return {
        "boroughs": {b: {"observed_growth_2023_2024": float(obs_g[b]), "simulated_growth": float(sim_g[b]),
                         "trend_2015_2019": float(trend_g[b])} for b in idx},
        "growth_errors": {"abm": err_metrics(obs_g.loc[idx], sim_g.loc[idx]),
                          "baseline_trend": err_metrics(obs_g.loc[idx], trend_g.loc[idx]),
                          "baseline_zero": err_metrics(obs_g.loc[idx], pd.Series(0.0, index=idx))},
        "level_mape_2024": {"abm": mape(lvl_obs, lvl_sim), "baseline_trend": mape(lvl_obs, lvl_trend),
                            "baseline_zero_growth": mape(lvl_obs, lvl_zero)},
        "citywide_observed_growth_2023_2024": city_obs,
        "note": "Levels are compared by applying simulated growth to the PEP 2023 estimate, because the "
                "model is initialised from ACS 2019-2023 5-year counts, not PEP.",
    }


# ----------------------------------------------------------------------------- 3. traffic
def traffic_validation(obs: dict, seeds: list[int], agents: int) -> dict:
    t = obs["traffic"].set_index("nta2020")
    vols, vcs = [], []
    for s in seeds:
        m = run_model(SimParams(n_households=agents, years=1, seed=s))
        z = zone_frame(m, 0)
        vols.append(z["traffic_volume"])
        vcs.append(z["congestion"])
    total = pd.concat(vols, axis=1).mean(axis=1)
    # DOT counts are volumes per road segment; the comparable simulated quantity is volume per
    # unit of road capacity (the zone's volume/capacity intensity), fixed before comparison.
    sim = pd.concat(vcs, axis=1).mean(axis=1)
    idx = t.index.intersection(sim.index)
    idx = idx[(sim.loc[idx] > 0).values]
    o = np.log(t.loc[idx, "observed_daily_vol_per_segment"].clip(lower=1))
    p = np.log(sim.loc[idx].clip(lower=1))
    # calibration/test split of zones: fit log-linear scaling on half, test on the other half
    rng = np.random.default_rng(2023)
    perm = rng.permutation(len(idx))
    cal, test = perm[: len(idx) // 2], perm[len(idx) // 2:]
    slope, intercept = np.polyfit(p.iloc[cal], o.iloc[cal], 1)
    pred_test = intercept + slope * p.iloc[test]
    null_test = pd.Series(o.iloc[cal].mean(), index=o.iloc[test].index)
    return {"zones_with_counts": int(len(idx)),
            "spearman_all": float(stats.spearmanr(o, p).statistic),
            "spearman_zone_total_volume": float(stats.spearmanr(o, np.log(total.loc[idx].clip(lower=1))).statistic),
            "calibration_fit": {"slope": float(slope), "intercept": float(intercept), "n": int(len(cal))},
            "test_log_volume": err_metrics(o.iloc[test], pred_test),
            "test_null_mean": err_metrics(o.iloc[test], null_test),
            "note": "Observed: NYC DOT automated traffic counts (mean daily volume per counted segment, 2018+). "
                    "Simulated: zone traffic generated by the commute assignment. The counts were never used "
                    "to set the model, so the rank correlation is an external check."}


# ----------------------------------------------------------------------------- 4. development
def development_validation(obs: dict, seeds: list[int], agents: int) -> dict:
    pm = obs["permits"]
    found = pm[pm.work_type.isin(["Foundation"])].groupby("nta2020")["permits"].sum()
    adds = []
    for s in seeds:
        m = run_model(SimParams(n_households=agents, years=3, seed=s))
        z0, z3 = zone_frame(m, 0), zone_frame(m, 3)
        adds.append((z3["units"] - z0["units"]).clip(lower=0))
    sim = pd.concat(adds, axis=1).mean(axis=1)
    res = obs["zones"].set_index("zone_id")["residential"].astype(bool)
    idx = sim.index[res.reindex(sim.index).fillna(False).values]
    o = found.reindex(idx).fillna(0)
    p = sim.loc[idx]
    top_o = set(o.sort_values(ascending=False).index[:20])
    top_p = set(p.sort_values(ascending=False).index[:20])
    return {"zones": int(len(idx)),
            "spearman": float(stats.spearmanr(o, p).statistic),
            "top20_overlap": len(top_o & top_p),
            "note": "Observed: DOB NOW foundation permits since 2021 (a proxy for new construction starts). "
                    "Simulated: housing units added over 3 simulated years. Units and permits are different "
                    "quantities, so only rank agreement is assessed."}


# ----------------------------------------------------------------------------- 5. Monte Carlo
POLICY_SET = [
    {"type": "industrial_to_residential", "name": "LIC rezoning", "zone_ids": ["QN0201", "BK0104", "QN0161"],
     "params": {"far": 6}},
    {"type": "transit_corridor", "name": "Queens-Brooklyn corridor",
     "geometry": {"type": "LineString", "coordinates": [[-73.95, 40.745], [-73.92, 40.70], [-73.90, 40.66], [-73.88, 40.62]]}},
]
MC_KEYS = ["population", "avg_rent", "housing_units", "share_cost_burdened", "displacement_rate",
           "avg_commute_min", "congestion_index", "gentrification_risk_mean", "employment"]


def monte_carlo(seeds: list[int], agents: int, years: int = 5) -> dict:
    base, pol, diffs = {k: [] for k in MC_KEYS}, {k: [] for k in MC_KEYS}, {k: [] for k in MC_KEYS}
    for s in seeds:
        p = SimParams(n_households=agents, years=years, seed=s)
        b = run_model(p).datacollector.get_model_vars_dataframe().iloc[-1]
        i = run_model(p, POLICY_SET).datacollector.get_model_vars_dataframe().iloc[-1]
        for k in MC_KEYS:
            base[k].append(float(b[k]))
            pol[k].append(float(i[k]))
            diffs[k].append(float(i[k] - b[k]))
    out = {"seeds": len(seeds), "agents": agents, "years": years,
           "baseline_final": {k: ci95(v) for k, v in base.items()},
           "intervention_final": {k: ci95(v) for k, v in pol.items()},
           "paired_effect": {}}
    for k, d in diffs.items():
        c = ci95(d)
        lo, hi = c["ci95_mean"]
        c["significant_at_95"] = bool(lo > 0 or hi < 0)
        c["cv_baseline"] = float(np.std(base[k], ddof=1) / abs(np.mean(base[k]))) if np.mean(base[k]) else None
        out["paired_effect"][k] = c
    return out


# ----------------------------------------------------------------------------- 6. sensitivity
SENS_PARAMS = ["rental_price_elasticity", "rent_inflation", "housing_development_rate", "relocation_sensitivity",
               "access_capitalization", "population_growth", "base_mobility"]
SENS_OUT = ["avg_rent", "share_cost_burdened", "displacement_rate", "housing_units", "avg_commute_min",
            "gentrification_risk_mean"]


def sensitivity(seeds: list[int], agents: int, years: int = 5) -> dict:
    def mean_out(p: SimParams) -> dict:
        rows = [run_model(replace(p, seed=s)).datacollector.get_model_vars_dataframe().iloc[-1] for s in seeds]
        return {k: float(np.mean([r[k] for r in rows])) for k in SENS_OUT}

    base_p = SimParams(n_households=agents, years=years)
    ref = mean_out(base_p)
    table = {}
    for name in SENS_PARAMS:
        v0 = getattr(base_p, name)
        row = {}
        for f, lab in [(0.5, "-50%"), (1.5, "+50%")]:
            out = mean_out(replace(base_p, **{name: v0 * f}))
            row[lab] = {k: (out[k] - ref[k]) / ref[k] if ref[k] else None for k in SENS_OUT}
        # elasticity-style summary: |relative output change| / 0.5 averaged over both directions
        row["max_abs_rel_change"] = {k: max(abs(row["-50%"][k] or 0), abs(row["+50%"][k] or 0)) for k in SENS_OUT}
        table[name] = {"default": v0, **row}
    return {"seeds": len(seeds), "agents": agents, "reference": ref, "parameters": table}


# ----------------------------------------------------------------------------- report
def pct(x, d=1):
    return "–" if x is None else f"{x * 100:.{d}f}%"


def num(x, d=3):
    return "–" if x is None else f"{x:.{d}f}"


def write_report(r: dict) -> str:
    rv, pv, tv, dv, mc, se = r["rent"], r["population"], r["traffic"], r["development"], r["monte_carlo"], r["sensitivity"]
    L = []
    a = L.append
    a("# Model validation report\n")
    a(f"Generated {r['generated_at']} by `backend/validation/validate.py` "
      f"({r['config']['seeds']} seeds × {r['config']['agents']:,} household agents for the back-tests; runtime "
      f"{r['runtime_s']:.0f} s). All numbers below are produced by that script; re-running it with the same "
      "arguments reproduces them exactly (deterministic seeds).\n")
    a("> **How to read this.** SimCity AI is a scenario model, not a forecasting system. The checks below test "
      "whether its mechanisms reproduce *held-out* observations better than simple baselines. They do not show "
      "that individual zone predictions are accurate. Where the model does not beat a naive baseline this is "
      "stated plainly.\n")
    a("## Data split and leakage control\n")
    a("| Stage | Window | Used for |\n|---|---|---|")
    a("| Initialisation | ACS 2019–2023, PLUTO 2024/25, GTFS current | starting state of agents and zones |")
    a("| Calibration | ZORI 2015–2019 | citywide rent drift estimate |")
    a("| Validation | ZORI 2021–2023 | choosing between candidate drift values |")
    a("| Test (held-out) | ZORI 2024–2025, Census PEP 2024 | evaluating the full agent-based model |")
    a("| External checks | NYC DOT counts 2018+, DOB permits 2021+ | rank agreement of traffic and development |")
    a("\nThe model never reads ZORI, PEP or DOT data; 2020–2021 are excluded from calibration because of the "
      "pandemic rent shock.\n")

    a("## 1. Rents\n")
    c = rv["calibration"]
    a(f"**Calibration (2015–2019):** annual citywide ZORI growth on a constant zone panel = "
      + ", ".join(pct(g) for g in c["annual_growth"]) + f"; mean drift **{pct(c['drift_estimate'], 2)}**.\n")
    v = rv["validation"]
    a(f"**Validation (2021–2023):** observed citywide growth {', '.join(pct(g) for g in v['observed'])}. "
      "Mean absolute error of candidate drift values: "
      + ", ".join(f"{k.replace('_', ' ')} ({pct(v['candidates'][k], 2)}) = {pct(e, 2)}" for k, e in v["mean_abs_error"].items())
      + f". Chosen: **{v['chosen'].replace('_', ' ')} = {pct(v['chosen_value'], 2)}**.\n")
    a("**Test (held-out 2024–2025), zone-level cumulative rent growth since 2023** — ABM (mean over seeds) vs. "
      "naive baselines. Errors are in growth-rate units (0.01 = 1 percentage point).\n")
    a("| Horizon | Zones | Model | MAE | RMSE | R² | Spearman | Bias |\n|---|---|---|---|---|---|---|---|")
    for y, t in rv["test"].items():
        for lab, k in [("ABM", "abm"), ("Uniform drift", "baseline_uniform_drift"), ("Persistence (2022→23)", "baseline_persistence")]:
            e = t[k]
            a(f"| {y} | {t['zones_compared']} | {lab} | {num(e['mae'])} | {num(e['rmse'])} | {num(e['r2'], 2)} | "
              f"{num(e.get('spearman'), 2)} | {num(e['bias'])} |")
    a("")
    for y, t in rv["test"].items():
        cs = t["citywide"]
        a(f"- Citywide {BASE_YEAR}→{y}: observed ZORI growth {pct(cs['observed_growth'])}, simulated "
          f"{pct(cs['simulated_growth']['mean'])} (95% CI of mean {pct(cs['simulated_growth']['ci95_mean'][0])} to "
          f"{pct(cs['simulated_growth']['ci95_mean'][1])}); absolute error {pct(cs['abs_error'])}.")
    if rv.get("partial_2026"):
        a(f"- {rv['partial_2026']['note']}: observed 2023→2026 growth {pct(rv['partial_2026']['observed_growth_2023_2026'])}.")
    a("\n*Caveat:* the model's rents are ACS gross rents paid by all renters while ZORI measures asking rents on "
      "new leases; only growth rates are compared.\n")

    a("## 2. Population (Census PEP 2024, held-out)\n")
    a("| Borough | Observed growth 2023→24 | Simulated (1 yr) | 2015–19 trend |\n|---|---|---|---|")
    for b, d in pv["boroughs"].items():
        a(f"| {b} | {pct(d['observed_growth_2023_2024'], 2)} | {pct(d['simulated_growth'], 2)} | {pct(d['trend_2015_2019'], 2)} |")
    ge = pv["growth_errors"]
    a(f"\nGrowth MAE: ABM {pct(ge['abm']['mae'], 2)}, 2015–19 trend {pct(ge['baseline_trend']['mae'], 2)}, "
      f"zero growth {pct(ge['baseline_zero']['mae'], 2)}. 2024 level MAPE (growth applied to PEP 2023): ABM "
      f"{pct(pv['level_mape_2024']['abm'], 2)}, trend {pct(pv['level_mape_2024']['baseline_trend'], 2)}, "
      f"zero growth {pct(pv['level_mape_2024']['baseline_zero_growth'], 2)}. Observed citywide growth "
      f"{pct(pv['citywide_observed_growth_2023_2024'], 2)}. {pv['note']}\n")

    a("## 3. Traffic (external check)\n")
    tt, tn = tv["test_log_volume"], tv["test_null_mean"]
    a(f"Zones with DOT counts: {tv['zones_with_counts']}. Spearman rank correlation, simulated vs observed: "
      f"**{num(tv['spearman_all'], 2)}** for traffic intensity (simulated volume per unit road capacity vs observed "
      f"volume per counted segment); {num(tv['spearman_zone_total_volume'], 2)} for simulated zone-total volume. A log-linear scaling fitted on a random half of zones (calibration) "
      f"and tested on the other half gives R² = {num(tt['r2'], 2)}, RMSE = {num(tt['rmse'], 2)} log units "
      f"(null model RMSE {num(tn['rmse'], 2)}). {tv['note']}\n")

    a("## 4. Development locations (external check)\n")
    a(f"Residential zones: {dv['zones']}. Spearman rank correlation between simulated units added (3 years) and "
      f"DOB foundation permits since 2021: **{num(dv['spearman'], 2)}**; overlap of the top-20 zones: "
      f"{dv['top20_overlap']}/20. {dv['note']}\n")

    a(f"## 5. Monte Carlo uncertainty ({mc['seeds']} seeds, {mc['agents']:,} agents, {mc['years']} years)\n")
    a("Final-year baseline outputs and the paired intervention effect (LIC rezoning + Queens–Brooklyn transit "
      "corridor) with 95% confidence intervals of the mean across seeds.\n")
    a("| Output | Baseline mean | Baseline CV | Effect (mean) | Effect 95% CI | Significant |\n|---|---|---|---|---|---|")
    for k, e in mc["paired_effect"].items():
        b = mc["baseline_final"][k]
        a(f"| {k} | {b['mean']:,.4g} | {pct(e['cv_baseline'], 2)} | {e['mean']:+,.4g} | "
          f"[{e['ci95_mean'][0]:+,.4g}, {e['ci95_mean'][1]:+,.4g}] | {'yes' if e['significant_at_95'] else 'no'} |")
    a("\nEffects whose interval spans zero cannot be distinguished from agent-sampling noise at this agent count; "
      "use more agents and seeds before interpreting them.\n")

    a(f"## 6. Sensitivity analysis (one-at-a-time ±50%, {se['seeds']} seeds × {se['agents']:,} agents)\n")
    a("Relative change of final-year outputs versus the default parameter set.\n")
    hdr = "| Parameter (default) | Change | " + " | ".join(SENS_OUT) + " |"
    a(hdr)
    a("|" + "---|" * (len(SENS_OUT) + 2))
    for name, row in se["parameters"].items():
        for lab in ["-50%", "+50%"]:
            a(f"| {name} ({row['default']:g}) | {lab} | " + " | ".join(pct(row[lab][k], 1) for k in SENS_OUT) + " |")
    a("\nThe sensitivity runs use the baseline (no interventions), so `access_capitalization`, which only acts when "
      "transit access changes, has no effect here; it matters for transit-station and corridor scenarios.\n")
    ranks = sorted(se["parameters"].items(), key=lambda kv: -kv[1]["max_abs_rel_change"]["avg_rent"])
    a("\nMost influential for average rent: " + ", ".join(f"{n} ({pct(r['max_abs_rel_change']['avg_rent'], 1)})" for n, r in ranks[:3]) + ".\n")

    a("## Conclusions\n")
    for line in r["conclusions"]:
        a(f"- {line}")
    a("")
    return "\n".join(L)


def conclusions(r: dict) -> list[str]:
    out = []
    t = r["rent"]["test"]
    for y, d in t.items():
        abm, uni, per = d["abm"]["mae"], d["baseline_uniform_drift"]["mae"], d["baseline_persistence"]["mae"]
        best = min([("ABM", abm), ("uniform drift", uni), ("persistence", per)], key=lambda x: x[1])
        out.append(f"Zone rent growth {BASE_YEAR}→{y}: ABM MAE {pct(abm, 2)} vs uniform drift {pct(uni, 2)} and "
                   f"persistence {pct(per, 2)} — best: {best[0]}. Zone-level R² of the ABM = {num(d['abm']['r2'], 2)}.")
    ge = r["population"]["growth_errors"]
    out.append(f"Borough population growth 2023→24: ABM MAE {pct(ge['abm']['mae'], 2)} vs 2015–19 trend "
               f"{pct(ge['baseline_trend']['mae'], 2)} and zero-growth {pct(ge['baseline_zero']['mae'], 2)}.")
    out.append(f"Traffic intensity ranks agree with DOT counts with Spearman ρ = {num(r['traffic']['spearman_all'], 2)}; "
               f"development ranks agree with DOB permits with ρ = {num(r['development']['spearman'], 2)}.")
    sig = [k for k, e in r["monte_carlo"]["paired_effect"].items() if e["significant_at_95"]]
    out.append("Intervention effects distinguishable from seed noise at 95%: " + (", ".join(sig) if sig else "none") + ".")
    out.append("The model is suitable for comparing scenarios under identical assumptions; it is not validated "
               "for point forecasts of individual neighbourhoods.")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--agents", type=int, default=2000)
    ap.add_argument("--sens-seeds", type=int, default=5)
    ap.add_argument("--sens-agents", type=int, default=1000)
    a = ap.parse_args()
    t0 = time.time()
    seeds = list(range(1, a.seeds + 1))
    obs = load_observations()
    r = {"generated_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
         "config": {"seeds": a.seeds, "agents": a.agents, "sens_seeds": a.sens_seeds, "sens_agents": a.sens_agents,
                    "default_params": asdict(SimParams())}}
    print("rent…", flush=True)
    r["rent"] = rent_validation(obs, seeds, a.agents)
    print("population…", flush=True)
    r["population"] = population_validation(obs, seeds, a.agents)
    print("traffic…", flush=True)
    r["traffic"] = traffic_validation(obs, seeds[:5], a.agents)
    print("development…", flush=True)
    r["development"] = development_validation(obs, seeds[:10], a.agents)
    print("monte carlo…", flush=True)
    r["monte_carlo"] = monte_carlo(seeds, a.agents)
    print("sensitivity…", flush=True)
    r["sensitivity"] = sensitivity(list(range(101, 101 + a.sens_seeds)), a.sens_agents)
    r["runtime_s"] = time.time() - t0
    r["conclusions"] = conclusions(r)
    DOCS.mkdir(exist_ok=True)
    (DOCS / "validation_results.json").write_text(json.dumps(r, indent=1, default=float))
    (DOCS / "model_validation.md").write_text(write_report(r))
    print(f"done in {r['runtime_s']:.0f}s")
    print("\n".join(r["conclusions"]))


if __name__ == "__main__":
    main()
