"""Tolerance accuracy of the agent-based model on held-out rents.

Share of residential zones whose simulated rent growth (2023 -> 2024 and 2023 -> 2025, mean of the same
20 seeds x 2,000 agents used in validation/validate.py) lies within +/-3 and +/-5 percentage points of the
observed Zillow growth, next to the uniform-drift and persistence baselines at the same tolerance.
Tolerances are fixed in advance; nothing is tuned on the result.

Usage (from backend/):  PYTHONPATH=. python -m ml.abm_hit_rate
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.sim.model import SimParams
from validation.validate import BASE_YEAR, load_observations, run_model, zone_frame

ROOT = Path(__file__).resolve().parents[2]
TOLS = (0.03, 0.05)


def main() -> None:
    obs = load_observations()
    piv, zones = obs["rent_piv"], obs["zones"].set_index("zone_id")
    drift = SimParams().rent_inflation
    sims = {2024: [], 2025: []}
    for s in range(20):
        m = run_model(SimParams(n_households=2000, years=2, seed=s, rent_inflation=drift))
        z0 = zone_frame(m, 0)
        for y in sims:
            sims[y].append((zone_frame(m, y - BASE_YEAR)["rent"] / z0["rent"] - 1).rename(s))
    out = {"tolerances_pp": [t * 100 for t in TOLS], "seeds": 20, "agents": 2000, "years": {}}
    for y, lst in sims.items():
        sim = pd.concat(lst, axis=1).mean(axis=1)
        o = (piv[y] / piv[BASE_YEAR] - 1).dropna()
        idx = o.index.intersection(sim.index[zones.loc[sim.index, "residential"].astype(bool)])
        o, p = o.loc[idx], sim.loc[idx]
        h = y - BASE_YEAR
        uni = pd.Series((1 + drift) ** h - 1, index=idx)
        per = (1 + (piv[2023] / piv[2022] - 1).reindex(idx)) ** h - 1
        row = {"zones": int(len(idx))}
        for t in TOLS:
            k = f"within_{int(t * 100)}pp"
            row[k] = {"abm": float((abs(p - o) <= t).mean()), "uniform_drift": float((abs(uni - o) <= t).mean()),
                      "persistence": float((abs(per - o) <= t).dropna().mean())}
        # direction relative to the city: does the model put the zone on the right side of the median?
        row["above_median_agreement"] = {"abm": float(((p > p.median()) == (o > o.median())).mean()),
                                         "persistence": float(((per > per.median()) == (o > o.median()))[per.notna()].mean())}
        out["years"][str(y)] = row
        print(y, json.dumps(row))
    (ROOT / "docs" / "ml" / "abm_tolerance_accuracy.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
