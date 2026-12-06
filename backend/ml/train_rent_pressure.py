"""Rent-pressure classifier: which neighbourhoods will see above-median rent growth next year?

Supervised learning on the project's real data (no synthetic rows):
  target   : zone rent growth year T-1 -> T (Zillow ZORI, aggregated to 2020 NTAs) above that year's
             cross-zone median (1) or not (0). Balanced by construction (base rate 50%).
  features : information available at the end of year T-1 only - recent ZORI growth, rent level
             relative to the city, citywide momentum, and static ACS / PLUTO / GTFS zone attributes.
  split    : by time, never by row. Train on target years 2019-2022, tune on 2023, test on 2024-2025.
             The test years are never seen during fitting or model selection.

Usage (from backend/):  PYTHONPATH=. python -m ml.train_rent_pressure
Writes docs/ml/rent_pressure_results.json, docs/ml/training_log.txt and backend/ml/rent_pressure_model.joblib.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score, log_loss, precision_score,
                             recall_score, roc_auc_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "processed"
OUT = ROOT / "docs" / "ml"
SEED = 42
TRAIN_YEARS, VAL_YEARS, TEST_YEARS = [2019, 2020, 2021, 2022], [2023], [2024, 2025]

STATIC = ["log_income", "pct_pop_near_station", "log_density", "renter_share", "zone_share_residential",
          "zone_share_manufacturing", "zone_share_commercial", "lu_share_industrial", "log_jobs_per_km2",
          "log_station_departures", "boro_BK", "boro_BX", "boro_MN", "boro_QN", "boro_SI"]
DYNAMIC = ["g_last", "g_prev", "g_3yr", "rent_rel_city", "city_g_last", "g_last_minus_city"]
FEATURES = DYNAMIC + STATIC


def log(msg: str, fh) -> None:
    print(msg)
    fh.write(msg + "\n")


def build_panel() -> pd.DataFrame:
    z = pd.read_csv(DATA / "zone_attributes.csv").set_index("zone_id")
    rent = pd.read_csv(DATA / "zone_rent_history.csv")
    piv = rent.pivot(index="nta2020", columns="year", values="zori")
    piv = piv[[c for c in piv.columns if c <= 2025]]          # 2026 is a partial year
    w = z["renter_occupied"].clip(lower=1)

    st = pd.DataFrame(index=z.index)
    st["log_income"] = np.log(z["median_income"].clip(lower=5000))
    st["pct_pop_near_station"] = z["pct_pop_near_station"].fillna(0)
    st["log_density"] = np.log1p(z["pop_density_km2"].fillna(0))
    st["renter_share"] = (z["renter_occupied"] / z["occupied_units"].replace(0, np.nan)).fillna(0)
    for c in ["zone_share_residential", "zone_share_manufacturing", "zone_share_commercial", "lu_share_industrial"]:
        st[c] = z[c].fillna(0)
    st["log_jobs_per_km2"] = np.log1p(z["est_jobs"].fillna(0) / z["area_km2"].clip(lower=0.05))
    st["log_station_departures"] = np.log1p(z["station_departures"].fillna(0))
    for b, code in [("BK", "Brooklyn"), ("BX", "Bronx"), ("MN", "Manhattan"), ("QN", "Queens"), ("SI", "Staten Island")]:
        st[f"boro_{b}"] = (z["borough"] == code).astype(float)

    rows = []
    for T in TRAIN_YEARS + VAL_YEARS + TEST_YEARS:
        cols = [T - 4, T - 3, T - 2, T - 1, T]
        p = piv[cols].dropna()
        g = lambda a, b: p[b] / p[a] - 1
        target_g = g(T - 1, T)
        ww = w.reindex(p.index).fillna(1)
        city_level = np.average(p[T - 1], weights=ww)
        city_g_last = float(np.average(g(T - 2, T - 1), weights=ww))
        d = pd.DataFrame({
            "zone_id": p.index, "year": T,
            "g_last": g(T - 2, T - 1).values, "g_prev": g(T - 3, T - 2).values, "g_3yr": g(T - 4, T - 1).values,
            "rent_rel_city": (p[T - 1] / city_level).values, "city_g_last": city_g_last,
            "target_growth": target_g.values,
            "y": (target_g > target_g.median()).astype(int).values,
        })
        d["g_last_minus_city"] = d["g_last"] - city_g_last
        rows.append(d)
    panel = pd.concat(rows, ignore_index=True)
    panel = panel.join(st, on="zone_id")
    return panel.dropna(subset=FEATURES)


def metrics(y, prob) -> dict:
    pred = (prob >= 0.5).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {"n": int(len(y)), "accuracy": float(accuracy_score(y, pred)), "precision": float(precision_score(y, pred, zero_division=0)),
            "recall": float(recall_score(y, pred, zero_division=0)), "f1": float(f1_score(y, pred, zero_division=0)),
            "roc_auc": float(roc_auc_score(y, prob)), "log_loss": float(log_loss(y, np.clip(prob, 1e-6, 1 - 1e-6))),
            "confusion": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)}}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    fh = open(OUT / "training_log.txt", "w")
    panel = build_panel()
    tr, va, te = (panel[panel.year.isin(Y)] for Y in (TRAIN_YEARS, VAL_YEARS, TEST_YEARS))
    log("SimCity AI - rent-pressure classifier training", fh)
    log(f"python {sys.version.split()[0]} | scikit-learn | seed {SEED}", fh)
    log(f"panel: {len(panel)} zone-years, {panel.zone_id.nunique()} zones, {len(FEATURES)} features", fh)
    log(f"train {TRAIN_YEARS}: {len(tr)} rows | validation {VAL_YEARS}: {len(va)} rows | test {TEST_YEARS}: {len(te)} rows", fh)
    log(f"target base rate (share above median): train {tr.y.mean():.3f}  val {va.y.mean():.3f}  test {te.y.mean():.3f}", fh)
    log("-" * 78, fh)

    Xtr, ytr, Xva, yva, Xte, yte = tr[FEATURES], tr.y, va[FEATURES], va.y, te[FEATURES], te.y
    candidates = {
        "logistic_regression": [make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=2000)) for c in (0.1, 1.0)],
        "random_forest": [RandomForestClassifier(n_estimators=400, max_depth=d, min_samples_leaf=5, random_state=SEED, n_jobs=-1) for d in (4, 8)],
        "gradient_boosting": [HistGradientBoostingClassifier(learning_rate=lr, max_depth=3, max_iter=300, l2_regularization=1.0,
                                                             early_stopping=False, random_state=SEED) for lr in (0.03, 0.1)],
    }
    selection = {}
    for name, models in candidates.items():
        best = None
        for mdl in models:
            mdl.fit(Xtr, ytr)
            pv = mdl.predict_proba(Xva)[:, 1]
            m = metrics(yva, pv)
            params = {k: v for k, v in mdl.get_params().items() if k in ("C", "logisticregression__C", "max_depth", "learning_rate")}
            log(f"[{name:20s}] {json.dumps(params):40s} val acc {m['accuracy']:.3f}  auc {m['roc_auc']:.3f}  logloss {m['log_loss']:.3f}", fh)
            if best is None or m["roc_auc"] > best[1]["roc_auc"]:
                best = (mdl, m, params)
        selection[name] = best
    log("-" * 78, fh)

    # learning curve of the gradient-boosting candidate (per boosting iteration, train vs validation)
    gb = HistGradientBoostingClassifier(learning_rate=selection["gradient_boosting"][2].get("learning_rate", 0.1), max_depth=3,
                                        max_iter=300, l2_regularization=1.0, early_stopping=False, random_state=SEED).fit(Xtr, ytr)
    curve = []
    for i, (ptr, pva) in enumerate(zip(gb.staged_predict_proba(Xtr), gb.staged_predict_proba(Xva)), start=1):
        if i % 10 == 0 or i == 1:
            curve.append({"iteration": i, "train_logloss": float(log_loss(ytr, ptr[:, 1])), "val_logloss": float(log_loss(yva, pva[:, 1])),
                          "train_acc": float(accuracy_score(ytr, ptr[:, 1] >= 0.5)), "val_acc": float(accuracy_score(yva, pva[:, 1] >= 0.5))})
            if i % 50 == 0 or i == 1:
                c = curve[-1]
                log(f"  boosting iter {i:3d}  train logloss {c['train_logloss']:.4f} acc {c['train_acc']:.3f} | val logloss {c['val_logloss']:.4f} acc {c['val_acc']:.3f}", fh)
    log("-" * 78, fh)

    winner = max(selection, key=lambda k: selection[k][1]["roc_auc"])
    log(f"selected on validation AUC: {winner} {selection[winner][2]}", fh)

    # refit every family on train + validation, evaluate once on the untouched test years
    Xtv, ytv = pd.concat([Xtr, Xva]), pd.concat([ytr, yva])
    test = {}
    for name, (mdl, _, _) in selection.items():
        mdl.fit(Xtv, ytv)
        test[name] = {"all": metrics(yte, mdl.predict_proba(Xte)[:, 1])}
        for Y in TEST_YEARS:
            msk = te.year == Y
            test[name][str(Y)] = metrics(yte[msk], mdl.predict_proba(Xte[msk])[:, 1])
    # naive baselines (no learning)
    persist = (te["g_last"] > te.groupby("year")["g_last"].transform("median")).astype(float)
    base = {"persistence_last_year": metrics(yte, persist.clip(0.001, 0.999).values),
            "majority_class": {"accuracy": float(max(yte.mean(), 1 - yte.mean()))}}
    for name in test:
        a = test[name]["all"]
        log(f"TEST {name:20s} acc {a['accuracy']:.3f}  precision {a['precision']:.3f}  recall {a['recall']:.3f}  f1 {a['f1']:.3f}  auc {a['roc_auc']:.3f}", fh)
    log(f"TEST {'persistence baseline':20s} acc {base['persistence_last_year']['accuracy']:.3f}", fh)
    log(f"TEST {'majority class':20s} acc {base['majority_class']['accuracy']:.3f}", fh)

    final = selection[winner][0]
    imp = None
    if hasattr(final, "feature_importances_"):
        imp = dict(sorted(zip(FEATURES, map(float, final.feature_importances_)), key=lambda x: -x[1]))
    else:
        from sklearn.inspection import permutation_importance
        pi = permutation_importance(final, Xte, yte, n_repeats=20, random_state=SEED, scoring="roc_auc")
        imp = dict(sorted(zip(FEATURES, map(float, pi.importances_mean)), key=lambda x: -x[1]))
    joblib.dump({"model": final, "features": FEATURES, "trained_on_years": TRAIN_YEARS + VAL_YEARS}, Path(__file__).with_name("rent_pressure_model.joblib"))
    res = {"task": "Classify NYC neighbourhoods (2020 NTAs) by whether next-year rent growth exceeds the cross-zone median",
           "split": {"train": TRAIN_YEARS, "validation": VAL_YEARS, "test": TEST_YEARS},
           "rows": {"train": len(tr), "validation": len(va), "test": len(te)}, "zones": int(panel.zone_id.nunique()),
           "features": FEATURES, "validation": {k: v[1] for k, v in selection.items()},
           "selected": {"model": winner, "params": selection[winner][2]}, "test": test, "baselines": base,
           "learning_curve_gradient_boosting": curve, "feature_importance": imp, "runtime_s": round(time.time() - t0, 1)}
    (OUT / "rent_pressure_results.json").write_text(json.dumps(res, indent=1))
    log(f"done in {res['runtime_s']}s -> docs/ml/rent_pressure_results.json", fh)
    fh.close()


if __name__ == "__main__":
    main()
