"""Transparent gentrification / displacement *risk* indicator.

Each component is a simulated change relative to the scenario's starting year,
scaled to 0–1 by a documented saturation threshold, then combined with
user-configurable weights (normalised to sum to 1). The composite is an
estimated risk indicator — NOT evidence that gentrification or displacement
has occurred. Demographic change alone does not establish displacement.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

# component -> (saturation threshold, description)
COMPONENTS = {
    "rent_growth": (0.15, "Zone market-rent growth above the citywide growth since the start year; 1.0 at ≥ +15 pts"),
    "value_growth": (0.15, "Estimated home-value growth above the citywide growth; 1.0 at ≥ +15 pts"),
    "income_change": (0.20, "Mean resident income growth above the citywide growth; 1.0 at ≥ +20 pts"),
    "affordability_loss": (0.10, "Rise in share of cost-burdened households (>30% of income) above the citywide rise; 1.0 at ≥ +10 pts"),
    "displacement": (0.05, "Share of households leaving the zone this year because housing became unaffordable; 1.0 at ≥ 5%"),
    "composition_change": (0.10, "Rise in share of households earning ≥ $125k above the citywide rise; 1.0 at ≥ +10 pts"),
}


@dataclass
class GentrificationWeights:
    rent_growth: float = 0.25
    value_growth: float = 0.10
    income_change: float = 0.15
    affordability_loss: float = 0.20
    displacement: float = 0.20
    composition_change: float = 0.10

    def normalised(self) -> dict[str, float]:
        d = asdict(self)
        s = sum(max(v, 0) for v in d.values()) or 1.0
        return {k: max(v, 0) / s for k, v in d.items()}


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _rel(new, old) -> float:
    if new is None or old in (None, 0):
        return 0.0
    return new / old - 1


def _diff(new, old) -> float:
    if new is None or old is None:
        return 0.0
    return new - old


def zone_gentrification(base: dict, cur: dict, weights: GentrificationWeights, city: dict | None = None) -> dict:
    """Components measure change in the zone *in excess of* the citywide change (``city``),
    so uniform inflation or citywide income growth does not register as gentrification."""
    c = city or {}
    raw = {
        "rent_growth": _rel(cur.get("rent"), base.get("rent")) - c.get("rent", 0.0),
        "value_growth": _rel(cur.get("home_value"), base.get("home_value")) - c.get("home_value", 0.0),
        "income_change": _rel(cur.get("mean_income"), base.get("mean_income")) - c.get("mean_income", 0.0),
        "affordability_loss": _diff(cur.get("share_burdened"), base.get("share_burdened")) - c.get("share_burdened", 0.0),
        "displacement": cur.get("displacement_rate") or 0.0,
        "composition_change": _diff(cur.get("share_high_income"), base.get("share_high_income")) - c.get("share_high_income", 0.0),
    }
    comps = {k: _clip01(v / COMPONENTS[k][0]) for k, v in raw.items()}
    w = weights.normalised()
    score = sum(w[k] * comps[k] for k in comps)
    out = {f"gc_{k}": round(v, 4) for k, v in comps.items()}
    out["gentrification_risk"] = round(score, 4)
    out["gentrification_level"] = "high" if score >= 0.5 else "moderate" if score >= 0.25 else "low"
    return out


def describe() -> dict:
    return {
        "label": "Estimated gentrification & displacement risk indicator (simulated)",
        "components": {k: {"threshold": t, "definition": d} for k, (t, d) in COMPONENTS.items()},
        "default_weights": GentrificationWeights().normalised(),
        "levels": {"low": "< 0.25", "moderate": "0.25 – 0.50", "high": "≥ 0.50"},
        "caveat": ("This is a modelled risk indicator derived from simulated changes. It is not an observation "
                   "and does not establish that displacement or gentrification has occurred. Demographic "
                   "change alone is not evidence of displacement."),
    }


def city_trend(base_rows: list[dict], rows: list[dict]) -> dict:
    """Citywide changes since year 0, so zone indicators measure *differential* change."""
    def wavg(rs, key, wkey):
        v = [(r[key], r[wkey]) for r in rs if r.get(key) is not None and r.get(wkey)]
        tw = sum(x[1] for x in v)
        return sum(x[0] * x[1] for x in v) / tw if tw else None
    out = {}
    for key, wkey in (("rent", "units"), ("home_value", "units"), ("mean_income", "households")):
        b, c = wavg(base_rows, key, wkey), wavg(rows, key, wkey)
        out[key] = (c / b - 1) if b and c else 0.0
    for key in ("share_burdened", "share_high_income"):
        b, c = wavg(base_rows, key, "households"), wavg(rows, key, "households")
        out[key] = (c - b) if b is not None and c is not None else 0.0
    return out
