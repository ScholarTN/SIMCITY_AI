"""Agent initialisation, behaviour, interventions, determinism and analytics."""
import numpy as np
import pytest

from app.sim.agents import BusinessAgent, HouseholdAgent, LandlordAgent, WorkerAgent
from app.sim.gentrification import GentrificationWeights, zone_gentrification
from app.sim.model import SimCityModel, SimParams

N = 600


def run(policies=None, years=3, seed=11, **kw):
    m = SimCityModel(SimParams(n_households=N, years=years, seed=seed, **kw), policies or [])
    m.run()
    return m


@pytest.fixture(scope="module")
def base():
    return run()


def test_agent_initialisation():
    m = SimCityModel(SimParams(n_households=N, seed=3))
    hh = list(m.agents_by_type[HouseholdAgent])
    assert len(hh) == N
    assert len(m.agents_by_type[WorkerAgent]) > 0.8 * N
    assert len(m.agents_by_type[BusinessAgent]) >= 80
    assert len(m.agents_by_type[LandlordAgent]) == int(m.residential.sum())
    # households only in residential zones and occupancy bookkeeping consistent
    assert all(m.residential[h.zone] for h in hh)
    occ = np.bincount([h.zone for h in hh], minlength=m.city.n)
    assert np.allclose(occ, m.occupied)
    # scaled population matches ACS total within 3%
    pop = sum(h.size for h in hh) * m.unit_weight
    assert abs(pop / m.city.zones.population.sum() - 1) < 0.03
    # every employed worker belongs to a business that lists them
    for w in m.agents_by_type[WorkerAgent]:
        if w.employed:
            assert w in w.employer.employees
    # synthetic agents carry no personal identifiers
    assert not any(hasattr(h, a) for h in hh[:5] for a in ("name", "address", "ssn", "email"))


def test_simulation_progresses(base):
    df = base.datacollector.get_model_vars_dataframe()
    assert list(df.year) == [0, 1, 2, 3]
    assert len(base.zone_history) == 4
    assert df.avg_rent.iloc[-1] != df.avg_rent.iloc[0]
    assert (df.vacancy_rate.between(0, 0.5)).all()


def test_agents_move_and_respond(base):
    df = base.datacollector.get_model_vars_dataframe()
    assert df.relocation_rate.iloc[1:].sum() > 0
    hh = list(base.agents_by_type[HouseholdAgent])
    assert any(h.years_in_place < 3 for h in hh)


def test_rent_increase_triggers_displacement():
    m = SimCityModel(SimParams(n_households=N, seed=5))
    m.apply_policies()
    target = max(range(m.city.n), key=lambda i: m.occupied[i])
    shocked = [h for h in m.agents_by_type[HouseholdAgent]
               if h.zone == target and h.tenure == "renter" and not h.affordable]
    for h in shocked:
        h.housing_cost *= 3  # sudden tripling of rents in one zone
    m.year = 1
    m._reset_counters()
    m._update_market_potential()
    m.agents_by_type[HouseholdAgent].shuffle_do("step")
    assert m.displaced_from[target] > 0
    stayed = [h for h in shocked if h.zone == target and h.model is not None and h in m.agents_by_type[HouseholdAgent]]
    assert len(stayed) < len(shocked)


def test_deterministic_seed():
    a = run(seed=99).datacollector.get_model_vars_dataframe().drop(columns="income_distribution")
    b = run(seed=99).datacollector.get_model_vars_dataframe().drop(columns="income_distribution")
    c = run(seed=100).datacollector.get_model_vars_dataframe().drop(columns="income_distribution")
    assert a.equals(b)
    assert not a.equals(c)


def test_zoning_intervention_changes_capacity_and_housing(base):
    pol = {"type": "industrial_to_residential", "zone_ids": ["QN0201", "BK0104"], "params": {"far": 6}}
    m = run([pol])
    s = m.policy_summaries[0]
    assert s["effects"]["residential_capacity_units_added"] > 10000
    i = m.city.zone_index["QN0201"]
    assert m.capacity[i] > base.capacity[i]
    assert m.units[i] > base.units[i]  # developers built on the new entitlement
    assert m.industrial_space[i] < base.industrial_space[i]


def test_rezoning_activates_non_residential_zone():
    pol = {"type": "industrial_to_residential", "zone_ids": ["QN0161"], "params": {"far": 6}}
    m = run([pol])
    i = m.city.zone_index["QN0161"]
    assert m.residential[i] and m.units[i] > 0


def test_transit_intervention_changes_access_and_commutes(base):
    line = {"type": "LineString", "coordinates": [[-73.95, 40.745], [-73.92, 40.70], [-73.90, 40.66]]}
    m = run([{"type": "transit_corridor", "geometry": line}])
    assert m.policy_summaries[0]["effects"]["stations_added"] >= 2
    assert m.access.sum() > base.access.sum()
    assert m.transit_min.mean() < base.transit_min.mean()


def test_development_restriction_blocks_construction():
    zones = ["BK0101", "BK0102", "BK0103", "BK0104"]
    m = run([{"type": "development_restriction", "zone_ids": zones}])
    for z in zones:
        i = m.city.zone_index[z]
        assert m.units[i] <= m.capacity[i] + 1e-6


def test_affordable_housing_delivers_units():
    m = run([{"type": "affordable_housing", "zone_ids": ["BX0201"], "params": {"units": 3000}}])
    i = m.city.zone_index["BX0201"]
    assert m.affordable_units[i] * m.unit_weight > 1000


def test_gentrification_components_transparent():
    w = GentrificationWeights()
    base = {"rent": 2000, "home_value": 400000, "mean_income": 60000, "share_burdened": 0.4, "share_high_income": 0.1}
    cur = {"rent": 2600, "home_value": 520000, "mean_income": 78000, "share_burdened": 0.5,
           "share_high_income": 0.25, "displacement_rate": 0.05}
    out = zone_gentrification(base, cur, w)
    assert out["gentrification_risk"] == pytest.approx(1.0)
    assert {k for k in out if k.startswith("gc_")} == {f"gc_{k}" for k in w.normalised()}
    # uniform citywide change is not gentrification
    city = {"rent": 0.3, "home_value": 0.3, "mean_income": 0.3, "share_burdened": 0.1, "share_high_income": 0.15}
    cur2 = {**cur, "displacement_rate": 0.0}
    assert zone_gentrification(base, cur2, w, city)["gentrification_risk"] == pytest.approx(0.0)


def test_analytics_calculated_from_outputs(base):
    from app.sim import analytics
    res = base.results()
    ov = analytics.overview(res)
    assert ov["kpis"]["avg_rent"]["value"] == res["yearly"][-1]["avg_rent"]
    cmp = analytics.compare(res, res, {}, {})
    assert cmp["identical_starting_conditions"]
    assert all(v["diff"] == 0 for v in cmp["final"].values() if v["diff"] is not None)
