"""Mesa agents for SimCity AI.

Each agent represents ``model.unit_weight`` real-world entities (households,
workers or dwelling units) so that a few thousand agents can stand in for
New York City's ~3.3 million households. Agents hold *no* personal data: every
attribute is synthetic and drawn from zone-level statistical distributions.
"""
from __future__ import annotations

import math

import mesa
import numpy as np

INCOME_BRACKETS = [(0, 35000), (35000, 75000), (75000, 125000), (125000, 200000), (200000, math.inf)]
BRACKET_LABELS = ["<$35k", "$35–75k", "$75–125k", "$125–200k", "≥$200k"]
BUSINESS_CATEGORIES = ["retail", "food", "office", "services", "industrial"]


def income_bracket(income: float) -> int:
    for b, (lo, hi) in enumerate(INCOME_BRACKETS):
        if lo <= income < hi:
            return b
    return len(INCOME_BRACKETS) - 1


class HouseholdAgent(mesa.Agent):
    """A household (renter or owner) that evaluates housing and may relocate."""

    def __init__(self, model, zone: int, income: float, size: int, tenure: str,
                 housing_pref: str, transit_pref: float, housing_cost: float, affordable: bool = False):
        super().__init__(model)
        self.zone = zone
        self.income = float(income)
        self.size = int(size)
        self.tenure = tenure                    # "renter" | "owner"
        self.housing_pref = housing_pref        # "urban" | "space"
        self.transit_pref = float(transit_pref) # 0..1
        self.housing_cost = float(housing_cost) # monthly
        self.affordable = affordable            # occupies an income-restricted unit
        self.max_burden = 0.45 + 0.15 * model.random.random()  # tolerance before forced search
        self.workers: list[WorkerAgent] = []
        self.years_in_place = 0
        self.moved_this_year = False
        self.displacement_risk = 0.0

    # ---- derived attributes -------------------------------------------------
    @property
    def income_bracket(self) -> int:
        return income_bracket(self.income)

    @property
    def rent_budget(self) -> float:
        return 0.30 * self.income / 12

    @property
    def employment_zone(self) -> int | None:
        emp = [w.work_zone for w in self.workers if w.employed]
        return emp[0] if emp else None

    @property
    def burden(self) -> float:
        return self.housing_cost * 12 / max(self.income, 1.0)

    # ---- behaviour ----------------------------------------------------------
    def update_cost(self, zone_growth: float) -> None:
        if self.affordable:
            self.housing_cost = self.model.affordable_rent_share * self.income / 12
        elif self.tenure == "renter":
            self.housing_cost *= 1 + self.model.params.renter_passthrough * zone_growth
        else:  # owners: taxes/insurance/maintenance grow slower than market rents
            self.housing_cost *= 1 + 0.3 * zone_growth + 0.01

    def step(self) -> None:
        m = self.model
        self.moved_this_year = False
        self.years_in_place += 1
        burden = self.burden
        # displacement risk: how far housing cost exceeds what this household tolerates
        self.displacement_risk = float(np.clip((burden - 0.30) / max(self.max_burden - 0.30, 1e-6), 0, 1.5))
        forced = burden > self.max_burden and self.tenure == "renter" and not self.affordable
        voluntary = m.random.random() < m.params.base_mobility * m.params.relocation_sensitivity
        if not (forced or voluntary):
            return
        choice, utility_gain = m.choose_zone(self, forced=forced)
        if choice is None:
            if forced:
                m.displace_out(self)
            return
        if not forced and utility_gain < m.params.move_threshold / max(m.params.relocation_sensitivity, 0.05):
            return
        m.relocate(self, choice, forced=forced)


class WorkerAgent(mesa.Agent):
    """An employed (or job-seeking) member of a household."""

    def __init__(self, model, household: HouseholdAgent, income: float, car_available: bool, commute_pref: float):
        super().__init__(model)
        self.household = household
        self.income = float(income)
        self.employer: BusinessAgent | None = None
        self.car_available = car_available
        self.commute_pref = commute_pref  # minutes of commute tolerated before strong disutility
        self.mode = "transit"
        self.commute_km = 0.0
        self.commute_min = 0.0

    @property
    def employed(self) -> bool:
        return self.employer is not None

    @property
    def residence_zone(self) -> int:
        return self.household.zone

    @property
    def work_zone(self) -> int | None:
        return self.employer.zone if self.employer is not None else None

    def choose_mode(self) -> None:
        m = self.model
        if not self.employed:
            self.mode, self.commute_km, self.commute_min = "none", 0.0, 0.0
            return
        o, d = self.residence_zone, self.work_zone
        km = m.road_km[o, d]
        self.commute_km = float(km)
        if km < 1.6:
            self.mode, self.commute_min = "walk", float(km / 4.8 * 60)
            return
        transit = m.transit_min[o, d]
        transit_gc = transit * (1.25 - 0.5 * self.household.transit_pref)
        car = m.car_min[o, d]
        car_gc = car + m.parking_penalty[d] if self.car_available else math.inf
        if car_gc < transit_gc:
            self.mode, self.commute_min = "car", float(car)
        else:
            self.mode, self.commute_min = "transit", float(transit)

    def step(self) -> None:
        if not self.employed:
            self.model.job_search(self)
        self.choose_mode()


class BusinessAgent(mesa.Agent):
    """A firm (or group of establishments) that opens, expands or closes on profitability."""

    def __init__(self, model, zone: int, category: str, capacity: float, space_sqft: float,
                 base_revenue: float, margin0: float):
        super().__init__(model)
        self.zone = zone
        self.category = category
        self.capacity = float(capacity)          # worker agents it can employ
        self.space_sqft = float(space_sqft)
        self.revenue = float(base_revenue)
        self.base_revenue = float(base_revenue)
        self.base_potential = max(model.market_potential(zone, category), 1e-9)
        self.other_costs = base_revenue * (1 - margin0) - space_sqft * model.com_rent[zone]
        self.other_costs = max(self.other_costs, 0.3 * base_revenue)
        self.operating_costs = self.other_costs + space_sqft * model.com_rent[zone]
        self.customer_demand = self.base_potential
        self.employees: list[WorkerAgent] = []
        self.loss_years = 0
        self.open = True
        self.age = 0

    @property
    def margin(self) -> float:
        return (self.revenue - self.operating_costs) / max(self.revenue, 1e-9)

    def step(self) -> None:
        m = self.model
        self.age += 1
        g = m.params.economic_growth
        self.customer_demand = m.market_potential(self.zone, self.category)
        demand_ratio = self.customer_demand / self.base_potential
        staffing = min(1.0, len(self.employees) / max(self.capacity, 1e-9)) if self.capacity else 1.0
        self.revenue = self.base_revenue * (1 + g) ** m.year * demand_ratio ** 0.8 * (0.6 + 0.4 * staffing) \
            * math.exp(m.np_rng.normal(0, 0.05))
        self.other_costs *= 1 + m.params.wage_inflation
        if self.category == "industrial" and m.industrial_space0[self.zone] > 0:
            # loss of industrial floor area (e.g. rezoning) raises costs / forces relocation
            share = m.industrial_space[self.zone] / m.industrial_space0[self.zone]
            if share < 0.999 and m.random.random() > share:
                self.loss_years = 99
        self.operating_costs = self.other_costs + self.space_sqft * m.com_rent[self.zone]
        if self.margin < -0.03:
            self.loss_years += 1
        else:
            self.loss_years = 0
        if self.loss_years >= 2:
            m.close_business(self)
            return
        if self.margin > 0.12 and m.com_space_free(self.zone) > self.space_sqft * 0.1:
            grow = 0.1 * self.capacity
            self.capacity += grow
            m.com_used[self.zone] += self.space_sqft * 0.1
            self.space_sqft *= 1.1
            m.expansions += 1


class LandlordAgent(mesa.Agent):
    """Aggregate landlord/developer for one zone's housing stock."""

    def __init__(self, model, zone: int):
        super().__init__(model)
        self.zone = zone

    # attributes are views onto model arrays so policies & households share one state
    @property
    def rental_price(self) -> float:
        return float(self.model.rent[self.zone])

    @property
    def available_units(self) -> float:
        return float(self.model.units[self.zone] - self.model.occupied[self.zone])

    @property
    def vacancy_rate(self) -> float:
        u = self.model.units[self.zone]
        return float(max(0.0, 1 - self.model.occupied[self.zone] / u)) if u > 0 else 0.0

    @property
    def property_value(self) -> float:
        return float(self.model.unit_value(self.zone))

    @property
    def development_capacity(self) -> float:
        z = self.zone
        return float(max(0.0, self.model.capacity[z] - self.model.units[z] - self.model.pipeline[z]))

    def step(self) -> None:
        m, z, p = self.model, self.zone, self.model.params
        if m.units[z] <= 0 and m.capacity[z] <= 0 and m.pipeline_affordable[z] <= 0:
            return
        # 1. deliver units completed this year
        delivered = m.pipeline[z]
        m.units[z] += delivered
        m.new_units_year[z] = delivered
        m.pipeline[z] = 0.0
        aff = min(m.pipeline_affordable[z], m.pipeline_affordable_total[z] * 0.5 + 1e-9) if m.pipeline_affordable[z] > 0 else 0
        if aff > 0:
            m.units[z] += aff
            m.affordable_units[z] += aff
            m.pipeline_affordable[z] -= aff
            m.new_units_year[z] += aff
        # 2. rent adjustment from realised demand (occupancy + unmet applications)
        target_occ = m.units[z] * (1 - p.target_vacancy)
        if target_occ >= 1:
            demand_ratio = (m.occupied[z] + 0.5 * m.applicants[z]) / target_occ
        else:  # newly activated zone: demand signalled by the city's housing market
            demand_ratio = m.city_demand_ratio
        access_gain = m.access[z] - m.access_prev[z]
        g = p.rent_inflation + p.rental_price_elasticity * (demand_ratio - 1) + p.access_capitalization * access_gain
        g = float(np.clip(g, -0.08, 0.20))
        m.rent_growth[z] = g
        m.rent[z] *= 1 + g
        # 3. development decision when feasible and permitted by zoning capacity
        new_rent = m.rent[z] * 1.35
        value_per_unit = new_rent * 12 * (1 - 0.35) / p.cap_rate
        feasibility = value_per_unit / p.construction_cost_per_unit
        room = self.development_capacity
        # developers holding new entitlements also read citywide demand (zone signal is noisy at low agent counts)
        dev_demand = max(demand_ratio, m.city_demand_ratio) if m.policy_room[z] > 0 else demand_ratio
        if feasibility > 1 and dev_demand > 0.97 and room > 0:
            pressure = min(2.0, (feasibility - 1) * 2 + max(0.0, dev_demand - 1) * 5)
            build = min(room, p.housing_development_rate * m.units[z] * pressure)
            # newly rezoned capacity is built out faster: developers respond to new entitlements
            pol = min(m.policy_room[z], room - build)
            if pol > 0:
                extra = pol * p.rezoning_buildout_rate * min(1.0, pressure + 0.5)
                m.policy_room[z] -= extra
                build += extra
            m.pipeline[z] += build * (1 - p.affordable_share)
            m.pipeline_affordable[z] += build * p.affordable_share
            m.pipeline_affordable_total[z] += build * p.affordable_share
            m.units_started += build
