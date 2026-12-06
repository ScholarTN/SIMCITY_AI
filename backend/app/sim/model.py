"""SimCity AI agent-based model (Mesa 3).

One model step = one simulated year. Ordering within a year:
  1. macro-economy (income growth, in/out-migration)
  2. landlords/developers: deliver units, adjust rents, start construction
  3. businesses: revenue/cost update, close or expand; new firms enter
  4. workers: job search, travel-mode choice; car trips assigned to the network
  5. households: cost update, affordability check, relocation / displacement
  6. data collection (Mesa DataCollector + zone table)
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import mesa
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from .agents import (BRACKET_LABELS, BUSINESS_CATEGORIES, BusinessAgent, HouseholdAgent, LandlordAgent,
                     WorkerAgent, income_bracket)
from .citydata import CityData, load_city
from .gentrification import GentrificationWeights, city_trend, zone_gentrification
from .policies import apply_policy


@dataclass
class SimParams:
    n_households: int = 1000
    years: int = 5
    seed: int = 42
    population_growth: float = 0.004        # annual net in-migration of households
    economic_growth: float = 0.02           # real annual growth of incomes and firm revenues
    wage_inflation: float = 0.025
    rent_inflation: float = 0.03            # baseline nominal rent drift
    rental_price_elasticity: float = 0.6    # rent response to excess demand
    housing_development_rate: float = 0.012 # max share of stock started per year when feasible
    construction_cost_per_unit: float = 380000.0
    cap_rate: float = 0.05
    affordable_share: float = 0.2           # share of new construction that is income-restricted
    relocation_sensitivity: float = 1.0
    base_mobility: float = 0.10             # share of households that consider moving each year
    move_threshold: float = 0.15
    transportation_investment: float = 0.0  # 0..1: citywide transit frequency improvement
    target_vacancy: float = 0.035
    access_capitalization: float = 0.25
    renter_passthrough: float = 0.75
    churn_out: float = 0.03                 # households leaving NYC each year for non-housing reasons
    rezoning_buildout_rate: float = 0.15    # share of intervention-created capacity started per feasible year

    def to_dict(self) -> dict:
        return asdict(self)


class SimCityModel(mesa.Model):
    def __init__(self, params: SimParams, policies: list[dict] | None = None, city: CityData | None = None,
                 gentrification_weights: GentrificationWeights | None = None, progress_cb=None):
        super().__init__(seed=params.seed)
        self.params = params
        self.np_rng = np.random.default_rng(params.seed)
        self.city = city or load_city()
        self.gw = gentrification_weights or GentrificationWeights()
        self.progress_cb = progress_cb
        self.year = 0
        self.policies = policies or []
        self.policy_summaries: list[dict] = []
        self._init_environment()
        self._init_agents()
        self._init_transport()
        self._update_market_potential()
        self._spending_potential0 = self._spending_potential.copy()
        self._init_businesses()
        for wk in self.agents_by_type[WorkerAgent]:
            wk.choose_mode()
        self.zone_history: list[list[dict]] = []
        self.datacollector = mesa.DataCollector(model_reporters=self._reporters())
        self._reset_counters()
        self.zone_asc = np.zeros(len(self.rent))
        # equilibrate travel times, congestion and mode choice before the start year
        for _ in range(4):
            self._assign_trips()
            self._update_car_times()
            for wk in self.agents_by_type[WorkerAgent]:
                wk.choose_mode()
        self._assign_trips()
        self._calibrate_zone_constants()
        self.collect()
        self._baseline_snapshot()

    def _calibrate_zone_constants(self, iters: int = 30, reps: int = 4) -> None:
        """Calibrate zone-specific constants of the residential location choice model.

        Standard base-year calibration of discrete-choice land-use models: the constants
        absorb unobserved zone attributes (housing quality, schools, safety, ...). They are set
        so that, at base-year conditions, the expected number of voluntary movers entering each
        zone equals the number leaving it, i.e. the observed ACS 2019-2023 distribution of
        households is a steady state of the choice model. Without them year 1 shows an artificial
        reshuffle between boroughs. Only base-year data are used; the constants are then held
        fixed while policies and markets change.
        """
        res = np.flatnonzero(self.residential & (self.occupied > 0))
        if res.size < 2:
            return
        pos = {int(z): i for i, z in enumerate(res)}
        hh = [h for h in sorted(self.agents_by_type[HouseholdAgent], key=lambda a: a.unique_id) if h.zone in pos]
        rng = np.random.default_rng(self.params.seed + 7919)
        if len(hh) > 2000:
            hh = [hh[i] for i in rng.choice(len(hh), 2000, replace=False)]
        self.zone_asc[:] = 0.0
        U = np.vstack([self._zone_utility(h, res)[0] for h in hh])        # households x zones
        cur = np.array([pos[h.zone] for h in hh])
        rows = np.arange(len(hh))
        vac = np.maximum(self.units[res] - self.occupied[res], 0.5)
        logw = np.log(vac / vac.sum())
        k = min(15, res.size)
        thr = self.params.move_threshold / max(self.params.relocation_sensitivity, 0.05)
        asc = np.zeros(res.size)
        for _ in range(iters):
            inflow = np.zeros(res.size)
            outflow = np.zeros(res.size)
            for _r in range(reps):
                # candidate sets sampled by vacancy (Gumbel top-k) and choice as in choose_zone
                keys = logw[None, :] + rng.gumbel(size=U.shape)
                cand = np.argpartition(-keys, k - 1, axis=1)[:, :k]
                uu = np.take_along_axis(U + asc[None, :], cand, axis=1) + rng.gumbel(0, 0.1, size=cand.shape)
                j = np.argmax(uu, axis=1)
                dest = cand[rows, j]
                gain = uu[rows, j] - (U[rows, cur] + asc[cur])
                mv = (gain >= thr) & (dest != cur)
                inflow += np.bincount(dest[mv], minlength=res.size)
                outflow += np.bincount(cur[mv], minlength=res.size)
            asc = np.clip(asc + 0.3 * np.log((outflow + 1.0) / (inflow + 1.0)), -4.0, 4.0)
        w = self.occupied[res]
        self.zone_asc[res] = asc - np.average(asc, weights=w)

    # ======================================================================= setup
    def _init_environment(self) -> None:
        z = self.city.zones
        n = self.city.n
        p = self.params
        self.residential = z["residential"].to_numpy(bool, copy=True)
        occ_real = np.where(self.residential, z["occupied_units"].to_numpy(float, copy=True), 0.0)
        self.unit_weight = occ_real.sum() / p.n_households
        w = self.unit_weight
        self.units = occ_real / w / (1 - p.target_vacancy)
        unitsres = np.maximum(z["unitsres"].to_numpy(float, copy=True), 1.0)
        cap_ratio = np.maximum(z["residential_capacity_units"].fillna(0).to_numpy(float, copy=True) / unitsres, 1.0)
        self.capacity = self.units * cap_ratio
        self.occupied = np.zeros(n)
        self.rent = z["median_rent"].fillna(z["median_rent"].median()).to_numpy(float, copy=True)
        self.rent0 = self.rent.copy()
        self.rent_growth = np.zeros(n)
        self.pipeline = np.zeros(n)
        self.policy_room = np.zeros(n)  # capacity created by interventions (rezoning build-out)
        self.pipeline_affordable = np.zeros(n)
        self.pipeline_affordable_total = np.zeros(n)
        self.affordable_units = np.zeros(n)
        self.affordable_occupied = np.zeros(n)
        self.new_units_year = np.zeros(n)
        self.applicants = np.zeros(n)
        self.zoning_res_share = z["zone_share_residential"].fillna(0).to_numpy(float, copy=True)
        self.com_space = z["comarea"].to_numpy(float, copy=True) + 1.0
        self.com_used = self.com_space * 0.92
        self.industrial_space = z["factryarea"].to_numpy(float, copy=True)
        self.industrial_space0 = self.industrial_space.copy()
        self.com_rent = 45.0 * (self.rent / np.median(self.rent)) ** 0.8  # $/sqft/yr, scaled by housing market
        self.com_rent0 = self.com_rent.copy()
        self.cx = z["cx_m"].to_numpy(float, copy=True)
        self.cy = z["cy_m"].to_numpy(float, copy=True)
        self._euclid = np.hypot(self.cx[:, None] - self.cx[None, :], self.cy[:, None] - self.cy[None, :])
        self.area_km2 = z["area_km2"].to_numpy(float, copy=True)
        self.station_dist = z["mean_dist_station_m"].fillna(3000).to_numpy(float, copy=True)
        self.pct_near_station = z["pct_pop_near_station"].fillna(0).to_numpy(float, copy=True)
        self.stations_xy = self.city.stations_xy.copy()
        self.station_dep = self.city.station_departures.copy() * (1 + p.transportation_investment)
        self.extra_transit_links: list[tuple[int, int, float]] = []
        self.access = self._compute_access()
        self.access_norm = float(np.percentile(self.access, 99)) or 1.0
        self.access = np.clip(self.access / self.access_norm, 0, 1)
        self.access_prev = self.access.copy()
        # job slots in worker-agent units; workers ≈ employed residents
        self.est_jobs = z["est_jobs"].fillna(0).to_numpy(float, copy=True)
        self.job_capacity = self.est_jobs.copy()
        manhattan = (z["borough"] == "Manhattan").to_numpy()
        self.parking_penalty = np.where(manhattan, 25.0, 5.0)

    def _compute_access(self) -> np.ndarray:
        dx = self.cx[:, None] - self.stations_xy[None, :, 0]
        dy = self.cy[:, None] - self.stations_xy[None, :, 1]
        d = np.hypot(dx, dy)
        return (self.station_dep[None, :] * np.exp(-d / 800.0)).sum(axis=1)

    def _init_agents(self) -> None:
        p, z, rng = self.params, self.city.zones, self.np_rng
        occ = np.where(self.residential, z["occupied_units"].to_numpy(float, copy=True), 0)
        quota = occ / occ.sum() * p.n_households
        counts = np.floor(quota).astype(int)
        rem = p.n_households - counts.sum()
        counts[np.argsort(-(quota - counts), kind="stable")[:rem]] += 1
        income_med = z["median_income"].fillna(z["median_income"].median()).to_numpy(float, copy=True)
        self.ami = float(np.median(income_med[self.residential]))
        avg_size = np.where(occ > 0, z["population"].to_numpy(float, copy=True) / np.maximum(occ, 1), 2.5)
        owner_share = np.where(occ > 0, z["owner_occupied"].to_numpy(float, copy=True) / np.maximum(occ, 1), 0.3)
        self.landlords = {i: LandlordAgent(self, i) for i in range(self.city.n) if self.residential[i]}
        for i in np.flatnonzero(counts):
            for _ in range(counts[i]):
                inc = float(income_med[i] * math.exp(rng.normal(0, 0.8)))
                inc = float(np.clip(inc, 5000, 2_000_000))
                size = int(min(7, 1 + rng.poisson(max(avg_size[i] - 1, 0.1))))
                tenure = "owner" if rng.random() < owner_share[i] else "renter"
                pref = "space" if rng.random() < 0.35 else "urban"
                tpref = float(np.clip(rng.beta(2, 2) + 0.2 * self.access[i], 0, 1))
                size_f = min(1.3, 0.85 + 0.1 * (size - 1))
                cost = self.rent[i] * size_f * math.exp(rng.normal(0, 0.15))
                if tenure == "owner":
                    cost *= 1.1
                h = HouseholdAgent(self, i, inc, size, tenure, pref, tpref, cost)
                # tolerance is relative to the burden a household already lives with: forced
                # searches are triggered by *increases* in cost, not by pre-existing burden
                h.max_burden = max(h.max_burden, h.burden + 0.08)
                self.occupied[i] += 1
                n_workers = 0 if rng.random() < 0.12 else (1 if size == 1 or rng.random() < 0.55 else 2)
                for k in range(n_workers):
                    share = 1.0 if n_workers == 1 else (0.6 if k == 0 else 0.4)
                    car = bool(rng.random() < (0.25 + 0.1 * income_bracket(inc) + (0.25 if pref == "space" else 0) - 0.3 * self.access[i]))
                    wk = WorkerAgent(self, h, inc * share, car, float(rng.uniform(30, 60)))
                    h.workers.append(wk)

    def _init_businesses(self) -> None:
        z, rng = self.city.zones, self.np_rng
        workers = list(self.agents_by_type[WorkerAgent])
        n_w = len(workers)
        self.job_scale = n_w * 1.04 / self.est_jobs.sum()  # worker-agent slots per real job
        self.job_capacity = self.est_jobs * self.job_scale
        n_biz = int(np.clip(len(self.agents_by_type[HouseholdAgent]) // 4, 80, 2500))
        quota = self.job_capacity / self.job_capacity.sum() * n_biz
        counts = np.maximum(np.round(quota), (self.job_capacity > 0.5).astype(int)).astype(int)
        areas = {
            "office": z["officearea"].to_numpy(float, copy=True), "retail": z["retailarea"].to_numpy(float, copy=True) * 0.6,
            "food": z["retailarea"].to_numpy(float, copy=True) * 0.4,
            "services": np.clip(z["comarea"] - z["officearea"] - z["retailarea"], 0, None).to_numpy(float, copy=True),
            "industrial": z["factryarea"].to_numpy(float, copy=True),
        }
        for i in np.flatnonzero(counts):
            mix = np.array([areas[c][i] for c in BUSINESS_CATEGORIES]) + 1.0
            mix = mix / mix.sum()
            cap_each = self.job_capacity[i] / counts[i]
            space_each = self.com_space[i] * 0.92 / counts[i]
            for _ in range(counts[i]):
                cat = BUSINESS_CATEGORIES[int(rng.choice(len(mix), p=mix))]
                rev = cap_each / self.job_scale * 120000 * math.exp(rng.normal(0, 0.3))
                BusinessAgent(self, i, cat, cap_each, space_each, rev, float(max(-0.01, rng.normal(0.07, 0.05))))
        # initial employment: gravity choice of workplace zone, then a business with free capacity
        self._biz_by_zone_refresh()
        for wk in workers:
            self.job_search(wk, initial=True)

    def _biz_by_zone_refresh(self) -> None:
        self.biz_by_zone: dict[int, list[BusinessAgent]] = {}
        for b in self.agents_by_type[BusinessAgent]:
            self.biz_by_zone.setdefault(b.zone, []).append(b)

    def _init_transport(self) -> None:
        G = self.city.graph
        idx = self.city.zone_index
        n = self.city.n
        rows, cols, dists = [], [], []
        for a, b, d in G.edges(data="dist_m"):
            i, j = idx[a], idx[b]
            rows += [i, j]
            cols += [j, i]
            dists += [d * 1.25, d * 1.25]  # network detour factor
        self._edge_rows, self._edge_cols = np.array(rows), np.array(cols)
        self._edge_len = np.array(dists)
        dist_mat = csr_matrix((self._edge_len, (rows, cols)), shape=(n, n))
        self.road_km = dijkstra(dist_mat, directed=False) / 1000.0
        self.road_km[~np.isfinite(self.road_km)] = 50.0
        np.fill_diagonal(self.road_km, np.maximum(np.sqrt(self.area_km2) * 0.5, 0.4))
        self.vc = np.full(n, 0.8)
        lu_open = self.city.zones["lu_share_open_space"].fillna(0).to_numpy(float, copy=True)
        self.road_capacity_raw = np.sqrt(np.maximum(self.area_km2, 0.05)) * (1 - 0.7 * lu_open)
        self.road_capacity = None  # calibrated after first trip assignment
        self._update_car_times()
        self._update_transit_times()

    def _update_car_times(self) -> None:
        n = self.city.n
        speed = 28.0 / (1 + 0.15 * np.power(np.clip(self.vc, 0, 3), 4))  # BPR-style congestion
        edge_speed = (speed[self._edge_rows] + speed[self._edge_cols]) / 2
        t = csr_matrix((self._edge_len / 1000.0 / edge_speed * 60, (self._edge_rows, self._edge_cols)), shape=(n, n))
        self.car_min, self._car_pred = dijkstra(t, directed=False, return_predecessors=True)
        self.car_min[~np.isfinite(self.car_min)] = 180.0
        intra = self.road_km.diagonal() / speed * 60
        np.fill_diagonal(self.car_min, intra)
        self.car_min += 4.0  # parking / walking to the car

    def _update_transit_times(self) -> None:
        n = self.city.n
        has_rail = self.station_dist < 1200
        speed = np.where(has_rail, 25.0, 12.0)  # rail vs bus in-vehicle km/h
        edge_speed = np.minimum(speed[self._edge_rows], speed[self._edge_cols])
        rows, cols = list(self._edge_rows), list(self._edge_cols)
        tt = list(self._edge_len / 1000.0 / edge_speed * 60)
        for a, b, minutes in self.extra_transit_links:
            rows += [a, b]
            cols += [b, a]
            tt += [minutes, minutes]
        t = csr_matrix((tt, (rows, cols)), shape=(n, n))
        # duplicates (corridor links over existing edges) are summed by csr; take min instead
        t = t.tocoo()
        best: dict[tuple[int, int], float] = {}
        for r, c, v in zip(t.row, t.col, t.data):
            best[(r, c)] = min(v, best.get((r, c), math.inf))
        keys = list(best)
        t = csr_matrix(([best[k] for k in keys], ([k[0] for k in keys], [k[1] for k in keys])), shape=(n, n))
        inveh = dijkstra(t, directed=False)
        inveh[~np.isfinite(inveh)] = 240.0
        walk = np.minimum(self.station_dist / 80.0, 30.0)  # 80 m/min walking
        headway_wait = 4.0 / (1 + self.params.transportation_investment)
        self.transit_min = walk[:, None] + inveh + walk[None, :] + headway_wait
        np.fill_diagonal(self.transit_min, self.road_km.diagonal() / 12 * 60 + walk)

    # ======================================================================= policy hooks
    def add_stations(self, xy: list[tuple[float, float]], departures: float) -> None:
        pts = np.array(xy, dtype=float)
        self.stations_xy = np.vstack([self.stations_xy, pts])
        self.station_dep = np.concatenate([self.station_dep, np.full(len(pts), departures)])
        for x, y in pts:
            d = np.hypot(self.cx - x, self.cy - y)
            self.station_dist = np.minimum(self.station_dist, np.maximum(d * 0.9, 300))
            from shapely.geometry import Point
            buf = Point(x, y).buffer(800)
            for i in np.flatnonzero(d < 4000):
                g = self.city.geoms_metric[i]
                if g is not None and g.area > 0:
                    self.pct_near_station[i] = min(1.0, self.pct_near_station[i] + g.intersection(buf).area / g.area)
        self.access_prev = self.access.copy()
        self.access = np.clip(self._compute_access() / self.access_norm, 0, 1)
        self._transit_dirty = True

    def add_transit_links(self, zones: list[int], speed_kmh: float) -> None:
        for a, b in zip(zones[:-1], zones[1:]):
            km = self._euclid[a, b] / 1000.0
            self.extra_transit_links.append((a, b, km / speed_kmh * 60))
        self._transit_dirty = True

    def activate_zone(self, i: int) -> None:
        """Make a previously non-residential zone a housing market (after rezoning)."""
        if self.residential[i]:
            return
        self.residential[i] = True
        nb = [self.city.zone_index[n] for n in self.city.graph.neighbors(self.city.zones.at[i, "zone_id"])]
        nb = [j for j in nb if self.residential[j] and j != i] or list(np.flatnonzero(self.residential))
        self.rent[i] = float(np.mean(self.rent[nb]))
        self.rent0[i] = self.rent[i]
        self.landlords[i] = LandlordAgent(self, i)

    def nearest_zone(self, x: float, y: float) -> int:
        from shapely.geometry import Point
        pt = Point(x, y)
        for i, g in enumerate(self.city.geoms_metric):
            if g is not None and g.contains(pt):
                return i
        return int(np.argmin(np.hypot(self.cx - x, self.cy - y)))

    def apply_policies(self) -> None:
        self._transit_dirty = False
        for pol in self.policies:
            self.policy_summaries.append(apply_policy(self, pol))
        if self._transit_dirty:
            self._update_transit_times()

    # ======================================================================= behaviour helpers
    def unit_value(self, z: int) -> float:
        return self.rent[z] * 12 * (1 - 0.35) / self.params.cap_rate

    def market_potential(self, zone: int, category: str) -> float:
        if category in ("retail", "food", "services"):
            return float(self._spending_potential[zone])
        if category == "office":
            return float(self._labour_potential[zone])
        return 1.0 + 0.0 * zone

    def com_space_free(self, zone: int) -> float:
        return max(0.0, self.com_space[zone] - self.com_used[zone])

    def _update_market_potential(self) -> None:
        inc = np.zeros(self.city.n)
        for h in self.agents_by_type[HouseholdAgent]:
            inc[h.zone] += h.income
        decay = np.exp(-self._euclid / 2000.0)
        self._spending_potential = decay @ inc + 1.0
        workers = np.zeros(self.city.n)
        for h in self.agents_by_type[HouseholdAgent]:
            workers[h.zone] += len(h.workers)
        self._labour_potential = np.exp(-np.minimum(self.transit_min, self.car_min) / 45.0) @ workers + 1.0

    def job_search(self, worker: WorkerAgent, initial: bool = False) -> None:
        o = worker.residence_zone
        free = np.zeros(self.city.n)
        for zi, bl in self.biz_by_zone.items():
            free[zi] = sum(max(0.0, b.capacity - len(b.employees)) for b in bl)
        if free.sum() < 0.5:
            return
        tmin = np.minimum(self.transit_min[o], self.car_min[o] if worker.car_available else np.inf)
        weights = free * np.exp(-tmin / worker.commute_pref)
        if weights.sum() <= 0:
            return
        if not initial and self.random.random() < 0.3:  # frictional unemployment
            return
        zj = int(self.np_rng.choice(self.city.n, p=weights / weights.sum()))
        cands = [b for b in self.biz_by_zone.get(zj, []) if b.capacity - len(b.employees) > 0]
        if not cands:
            return
        b = max(cands, key=lambda c: (c.capacity - len(c.employees), -c.unique_id))
        b.employees.append(worker)
        worker.employer = b

    def close_business(self, b: BusinessAgent) -> None:
        for wk in b.employees:
            wk.employer = None
        b.employees = []
        self.com_used[b.zone] = max(0.0, self.com_used[b.zone] - b.space_sqft)
        self.closures += 1
        self.closures_by_zone[b.zone] += 1
        self.biz_by_zone[b.zone].remove(b)
        b.open = False
        b.remove()

    def _business_entry(self) -> None:
        """New firms open where demand per firm and free commercial/job capacity allow."""
        p = self.params
        for i in range(self.city.n):
            free_space = self.com_space_free(i)
            bl = self.biz_by_zone.get(i, [])
            employed_cap = sum(b.capacity for b in bl)
            free_jobs = self.job_capacity[i] * (1 + p.economic_growth) ** self.year - employed_cap
            if free_space < 2000 or free_jobs < 0.5:
                continue
            avg_cap = employed_cap / len(bl) if bl else max(free_jobs, 1.0)
            demand_growth = self._spending_potential[i] / self._spending_potential0[i]
            prob = min(0.9, 0.25 * free_jobs / max(avg_cap, 1e-6) * demand_growth)
            n_open = int(prob) + (1 if self.random.random() < prob - int(prob) else 0)
            for _ in range(min(n_open, 3)):
                cap = min(avg_cap, free_jobs)
                space = min(free_space * 0.5, cap / self.job_scale * 300)
                cats = ["retail", "food", "services", "office"] if self.zoning_res_share[i] > 0.2 else BUSINESS_CATEGORIES
                cat = cats[self.random.randrange(len(cats))]
                b = BusinessAgent(self, i, cat, cap, space, cap / self.job_scale * 120000, 0.08)
                self.biz_by_zone.setdefault(i, []).append(b)
                self.com_used[i] += space
                self.openings += 1
                self.openings_by_zone[i] += 1
                free_jobs -= cap
                free_space -= space

    def _zone_utility(self, h: HouseholdAgent, zones: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        size_f = min(1.3, 0.85 + 0.1 * (h.size - 1))
        cost = self.rent[zones] * size_f
        burden = cost * 12 / max(h.income, 1.0)
        commute = np.zeros(len(zones))
        emp = [w for w in h.workers if w.employed]
        for w in emp:
            d = w.work_zone
            t = np.minimum(self.transit_min[zones, d], self.car_min[zones, d] + self.parking_penalty[d] if w.car_available else np.inf)
            commute += t / len(emp)
        density = self.occupied[zones] * self.unit_weight / np.maximum(self.area_km2[zones], 0.1) / 20000.0
        amen = np.log1p(self._spending_potential[zones] / self._spending_potential.mean())
        dens_term = 0.3 * density if h.housing_pref == "urban" else -0.3 * density
        dev = self.new_units_year[zones] / np.maximum(self.units[zones], 1e-9) * 5 + \
            self.openings_by_zone_prev[zones] * 0.05
        u = (-4.0 * np.maximum(burden - 0.25, 0) - 1.2 * commute / 60.0 + 0.8 * h.transit_pref * self.access[zones]
             + 0.3 * amen + dens_term + np.clip(dev, 0, 0.5) + self.zone_asc[zones])
        return u, burden

    def choose_zone(self, h: HouseholdAgent, forced: bool) -> tuple[int | None, float]:
        vacancy = self.units - self.occupied
        vac_ok = np.flatnonzero((vacancy >= 0.5) & self.residential)
        # affordable unit eligibility
        aff_free = self.affordable_units - self.affordable_occupied
        eligible_aff = h.income <= self.affordable_income_limit * self.ami
        if vac_ok.size == 0:
            return None, 0.0
        k = min(15, vac_ok.size)
        pw = vacancy[vac_ok] / vacancy[vac_ok].sum()
        cands = self.np_rng.choice(vac_ok, size=k, replace=False, p=pw)
        if eligible_aff:
            aff_zones = np.flatnonzero(aff_free >= 1.0)
            if aff_zones.size:
                cands = np.unique(np.concatenate([cands, aff_zones[:5]]))
        u, burden = self._zone_utility(h, cands)
        if eligible_aff:
            aff_mask = aff_free[cands] >= 1.0
            u = np.where(aff_mask, u + 4.0 * np.maximum(burden - self.affordable_rent_share, 0), u)
            burden = np.where(aff_mask, self.affordable_rent_share, burden)
        u = u + self.np_rng.gumbel(0, 0.1, size=len(u))
        if forced:
            ok = burden <= h.max_burden * 0.95
            preferred = int(cands[int(np.argmax(u))])
            if not ok[int(np.argmax(u))]:
                self.applicants[preferred] += 1  # unmet demand: priced out of preferred zone
            if not ok.any():
                return None, 0.0
            u = np.where(ok, u, -np.inf)
        best = int(np.argmax(u))
        u_cur, _ = self._zone_utility(h, np.array([h.zone]))
        return int(cands[best]), float(u[best] - u_cur[0])

    def relocate(self, h: HouseholdAgent, zone: int, forced: bool) -> None:
        old = h.zone
        self.occupied[old] -= 1
        if h.affordable:
            self.affordable_occupied[old] -= 1
            h.affordable = False
        self.occupied[zone] += 1
        h.zone = zone
        h.years_in_place = 0
        h.moved_this_year = True
        size_f = min(1.3, 0.85 + 0.1 * (h.size - 1))
        h.housing_cost = self.rent[zone] * size_f
        if h.income <= self.affordable_income_limit * self.ami and self.affordable_units[zone] - self.affordable_occupied[zone] >= 1:
            h.affordable = True
            self.affordable_occupied[zone] += 1
            h.housing_cost = self.affordable_rent_share * h.income / 12
        if h.tenure == "owner":
            h.tenure = "renter" if self.random.random() < 0.5 else "owner"
        self.moves += 1
        self.moves_out_of_zone[old] += 1
        self.moves_into_zone[zone] += 1
        if forced:
            self.displaced += 1
            self.displaced_from[old] += 1

    def _place_new(self, h: HouseholdAgent, zone: int) -> None:
        h.zone = zone
        self.occupied[zone] += 1
        size_f = min(1.3, 0.85 + 0.1 * (h.size - 1))
        h.housing_cost = self.rent[zone] * size_f
        h.years_in_place = 0
        if h.income <= self.affordable_income_limit * self.ami and self.affordable_units[zone] - self.affordable_occupied[zone] >= 1:
            h.affordable = True
            self.affordable_occupied[zone] += 1
            h.housing_cost = self.affordable_rent_share * h.income / 12

    def displace_out(self, h: HouseholdAgent) -> None:
        self.displaced += 1
        self.displaced_out_city += 1
        self.displaced_from[h.zone] += 1
        self._remove_household(h)

    def _remove_household(self, h: HouseholdAgent) -> None:
        self.occupied[h.zone] -= 1
        if h.affordable:
            self.affordable_occupied[h.zone] -= 1
        for wk in h.workers:
            if wk.employer is not None:
                wk.employer.employees.remove(wk)
            wk.remove()
        h.workers = []
        h.remove()

    def _migration(self) -> None:
        p, rng = self.params, self.np_rng
        hh = sorted(self.agents_by_type[HouseholdAgent], key=lambda a: a.unique_id)
        n0 = len(hh)
        for h in hh:  # non-housing out-migration (jobs elsewhere, retirement, ...)
            if self.random.random() < p.churn_out:
                self._remove_household(h)
                self.out_migrants += 1
        n_new = max(0, int(round(n0 * (p.churn_out + p.population_growth))))
        incomes = [a.income for a in self.agents_by_type[HouseholdAgent]] or [self.ami]
        arrived = attempts = 0
        while arrived < n_new and attempts < 3 * n_new:
            attempts += 1
            inc = float(incomes[int(rng.integers(len(incomes)))] * math.exp(rng.normal(0.05, 0.3)))
            size = int(min(7, 1 + rng.poisson(1.3)))
            h = HouseholdAgent(self, 0, inc, size, "renter", "urban" if rng.random() < 0.7 else "space",
                               float(rng.beta(2, 2)), 0.0)
            h.max_burden = 0.55 + 0.15 * self.random.random()  # newcomers accept higher burdens
            zone, _ = self.choose_zone(h, forced=True)
            if zone is None:  # no affordable vacancy: arrival does not happen (unmet demand)
                h.remove()
                self.unmet_inmigration += 1
                continue
            self._place_new(h, zone)
            self.in_migrants += 1
            arrived += 1
            n_workers = 0 if rng.random() < 0.1 else (1 if size == 1 or rng.random() < 0.55 else 2)
            for k in range(n_workers):
                wk = WorkerAgent(self, h, inc * (1.0 if n_workers == 1 else 0.5), bool(rng.random() < 0.3),
                                 float(rng.uniform(30, 60)))
                h.workers.append(wk)

    # ======================================================================= traffic
    def _assign_trips(self) -> None:
        n = self.city.n
        od: dict[tuple[int, int], int] = {}
        for wk in self.agents_by_type[WorkerAgent]:
            if wk.mode == "car":
                key = (wk.residence_zone, wk.work_zone)
                od[key] = od.get(key, 0) + 1
        vol = np.zeros(n)
        pred = self._car_pred
        for (o, d), c in od.items():
            j = d
            vol[j] += c
            steps = 0
            while j != o and j >= 0 and steps < 500:
                j = pred[o, j]
                if j >= 0:
                    vol[j] += c
                steps += 1
        self.car_trips = sum(od.values())
        self.traffic_volume = vol * 2  # round trips
        if self.road_capacity is None:
            raw = self.traffic_volume / self.road_capacity_raw
            k = np.average(raw, weights=np.maximum(self.traffic_volume, 1e-9)) / 0.85 if raw.sum() > 0 else 1.0
            self.road_capacity = self.road_capacity_raw * max(k, 1e-9)
        vc_new = self.traffic_volume / self.road_capacity
        # method-of-successive-averages smoothing avoids year-to-year mode-choice oscillation
        self.vc = vc_new if not hasattr(self, "_vc_init") else 0.5 * self.vc + 0.5 * vc_new
        self._vc_init = True

    # ======================================================================= step
    def _reset_counters(self) -> None:
        n = self.city.n
        self.moves = self.displaced = self.displaced_out_city = 0
        self.out_migrants = self.in_migrants = self.unmet_inmigration = 0
        self.openings = self.closures = self.expansions = 0
        self.units_started = 0.0
        self.applicants = np.zeros(n)
        self.displaced_from = np.zeros(n)
        self.moves_out_of_zone = np.zeros(n)
        self.moves_into_zone = np.zeros(n)
        self.openings_by_zone_prev = getattr(self, "openings_by_zone", np.zeros(n))
        self.openings_by_zone = np.zeros(n)
        self.closures_by_zone = np.zeros(n)
        if not hasattr(self, "_spending_potential"):
            self._update_market_potential()
            self._spending_potential0 = self._spending_potential.copy()
        self.affordable_rent_share = getattr(self, "affordable_rent_share", 0.30)
        self.affordable_income_limit = getattr(self, "affordable_income_limit", 0.8)

    def _progress(self, frac: float, stage: str) -> None:
        if self.progress_cb:
            self.progress_cb(self.year, frac, stage)

    def step(self) -> None:
        if self.year == 0:
            self.apply_policies()
        self.year += 1
        p = self.params
        last_applicants = self.applicants.copy()
        self._reset_counters()
        self.applicants = last_applicants * 0.5  # carry-over unmet demand from last year
        self.access_prev_step = self.access.copy()
        # 1. macro economy
        for h in self.agents_by_type[HouseholdAgent]:
            h.income *= 1 + p.economic_growth + 0.5 * p.wage_inflation + self.np_rng.normal(0, 0.03)
        self._progress(0.05, "migration")
        self._migration()
        # 2. landlords / developers
        self._progress(0.2, "housing market")
        r = self.residential & (self.units > 0)
        self.city_demand_ratio = float((self.occupied[r].sum() + 0.5 * self.applicants[r].sum())
                                       / max(self.units[r].sum() * (1 - p.target_vacancy), 1e-9))
        for i in sorted(self.landlords):
            self.landlords[i].step()
        self.access_prev = self.access.copy()
        # commercial rents follow commercial occupancy and residential rent change
        occ_c = self.com_used / np.maximum(self.com_space, 1.0)
        self.com_rent *= 1 + 0.5 * self.rent_growth + 0.3 * (occ_c - 0.92)
        # 3. businesses
        self._progress(0.35, "businesses")
        self._update_market_potential()
        self.agents_by_type[BusinessAgent].shuffle_do("step")
        self._business_entry()
        # 4. workers
        self._progress(0.5, "workers & transport")
        self.agents_by_type[WorkerAgent].shuffle_do("step")
        self._assign_trips()
        self._update_car_times()
        # 5. households
        self._progress(0.65, "households")
        growth = self.rent_growth
        for h in self.agents_by_type[HouseholdAgent]:
            h.update_cost(growth[h.zone])
        self.agents_by_type[HouseholdAgent].shuffle_do("step")
        for wk in self.agents_by_type[WorkerAgent]:
            wk.choose_mode()
        self._progress(0.95, "analytics")
        self.collect()

    def run(self, years: int | None = None) -> None:
        for _ in range(years or self.params.years):
            self.step()

    # ======================================================================= analytics
    def _baseline_snapshot(self) -> None:
        self.base_zone = {r["zone_id"]: r for r in self.zone_history[0]}

    def collect(self) -> None:
        self.zone_history.append(self.zone_table())
        self.datacollector.collect(self)

    def zone_table(self) -> list[dict]:
        n = self.city.n
        z = self.city.zones
        w = self.unit_weight
        inc_sum = np.zeros(n)
        hh_n = np.zeros(n)
        hi_n = np.zeros(n)
        burden_sum = np.zeros(n)
        burdened = np.zeros(n)
        pop = np.zeros(n)
        risk = np.zeros(n)
        for h in self.agents_by_type[HouseholdAgent]:
            i = h.zone
            hh_n[i] += 1
            inc_sum[i] += h.income
            hi_n[i] += h.income_bracket >= 3
            b = h.burden
            burden_sum[i] += b
            burdened[i] += b > 0.30
            pop[i] += h.size
            risk[i] += h.displacement_risk
        commute = np.zeros(n)
        cw = np.zeros(n)
        for wk in self.agents_by_type[WorkerAgent]:
            if wk.employed:
                commute[wk.residence_zone] += wk.commute_min
                cw[wk.residence_zone] += 1
        emp = np.zeros(n)
        biz = np.zeros(n)
        for b in self.agents_by_type[BusinessAgent]:
            biz[b.zone] += 1
            emp[b.zone] += len(b.employees)
        rows = []
        for i in range(n):
            res = bool(self.residential[i])
            rows.append({
                "zone_id": z.at[i, "zone_id"], "year": self.year,
                "households": float(hh_n[i] * w), "population": float(pop[i] * w),
                "population_density_km2": float(pop[i] * w / max(self.area_km2[i], 0.01)),
                "mean_income": float(inc_sum[i] / hh_n[i]) if hh_n[i] else None,
                "share_high_income": float(hi_n[i] / hh_n[i]) if hh_n[i] else None,
                "rent": float(self.rent[i]) if res else None,
                "rent_growth": float(self.rent_growth[i]) if res else None,
                "home_value": float(self.unit_value(i)) if res else None,
                "units": float(self.units[i] * w), "capacity": float(self.capacity[i] * w),
                "vacancy_rate": float(max(0.0, 1 - self.occupied[i] / self.units[i])) if self.units[i] > 0 else None,
                "affordable_units": float(self.affordable_units[i] * w),
                "mean_burden": float(burden_sum[i] / hh_n[i]) if hh_n[i] else None,
                "share_burdened": float(burdened[i] / hh_n[i]) if hh_n[i] else None,
                "displacement_risk": float(risk[i] / hh_n[i]) if hh_n[i] else None,
                "displaced": float(self.displaced_from[i] * w),
                "displacement_rate": float(self.displaced_from[i] / max(hh_n[i] + self.displaced_from[i], 1)),
                "relocations_out": float(self.moves_out_of_zone[i] * w),
                "transit_access": float(self.access[i]), "pct_near_station": float(self.pct_near_station[i]),
                "traffic_volume": float(self.traffic_volume[i] * w) if hasattr(self, "traffic_volume") else 0.0,
                "congestion": float(self.vc[i]),
                "mean_commute_min": float(commute[i] / cw[i]) if cw[i] else None,
                "businesses": float(biz[i]), "employment": float(emp[i] * w),
                "openings": float(self.openings_by_zone[i]), "closures": float(self.closures_by_zone[i]),
                "new_units": float(self.new_units_year[i] * w),
            })
        if self.year > 0 and hasattr(self, "base_zone"):
            city = city_trend(list(self.base_zone.values()), rows)
            for r in rows:
                r.update(zone_gentrification(self.base_zone[r["zone_id"]], r, self.gw, city))
        else:
            for r in rows:
                r.update(zone_gentrification(r, r, self.gw))
        return rows

    def _reporters(self) -> dict:
        def hh(m):
            return list(m.agents_by_type[HouseholdAgent])

        def wk(m):
            return list(m.agents_by_type[WorkerAgent])

        def employed(m):
            return [w for w in wk(m) if w.employed]

        def rent_avg(m):
            r = m.residential & (m.units > 0)
            return float(np.average(m.rent[r], weights=m.units[r]))

        def rent_median_hh(m):
            c = [h.housing_cost for h in hh(m) if h.tenure == "renter"]
            return float(np.median(c)) if c else None

        def burden_med(m):
            return float(np.median([h.burden for h in hh(m)])) if hh(m) else None

        def share_burdened(m):
            h_ = hh(m)
            return float(np.mean([x.burden > 0.30 for x in h_])) if h_ else None

        def severe(m):
            h_ = hh(m)
            return float(np.mean([x.burden > 0.50 for x in h_])) if h_ else None

        def vacancy(m):
            r = m.residential
            return float(1 - m.occupied[r].sum() / m.units[r].sum())

        def commute_km(m):
            e = employed(m)
            return float(np.mean([w.commute_km for w in e])) if e else 0.0

        def commute_min(m):
            e = employed(m)
            return float(np.mean([w.commute_min for w in e])) if e else 0.0

        def mode_share(mode):
            return lambda m: float(np.mean([w.mode == mode for w in employed(m)])) if employed(m) else 0.0

        def access_share(m):
            h_ = hh(m)
            return float(np.mean([m.pct_near_station[x.zone] for x in h_])) if h_ else 0.0

        def congestion(m):
            v = m.traffic_volume
            return float(np.average(m.vc, weights=np.maximum(v, 1e-9))) if v.sum() > 0 else 0.0

        def income_dist(m):
            c = np.zeros(len(BRACKET_LABELS))
            for x in hh(m):
                c[x.income_bracket] += 1
            return (c / max(c.sum(), 1)).round(4).tolist()

        def gent_mean(m):
            vals = [r["gentrification_risk"] for r in m.zone_history[-1] if r["households"] > 0] if m.zone_history else []
            return float(np.mean(vals)) if vals else 0.0

        def gent_high(m):
            return int(sum(1 for r in m.zone_history[-1] if r["households"] > 0 and r["gentrification_risk"] >= 0.5)) if m.zone_history else 0

        w = lambda m: m.unit_weight  # noqa: E731
        return {
            "year": lambda m: m.year,
            "population": lambda m: float(sum(x.size for x in hh(m)) * w(m)),
            "households": lambda m: float(len(hh(m)) * w(m)),
            "household_agents": lambda m: len(hh(m)),
            "worker_agents": lambda m: len(wk(m)),
            "business_agents": lambda m: len(m.agents_by_type[BusinessAgent]),
            "population_density_km2": lambda m: float(sum(x.size for x in hh(m)) * w(m) / m.area_km2[m.residential].sum()),
            "mean_household_size": lambda m: float(np.mean([x.size for x in hh(m)])) if hh(m) else 0.0,
            "median_income": lambda m: float(np.median([x.income for x in hh(m)])) if hh(m) else 0.0,
            "income_distribution": income_dist,
            "avg_rent": rent_avg,
            "median_rent": rent_median_hh,
            "avg_home_value": lambda m: float(np.average([m.unit_value(i) for i in np.flatnonzero(m.residential)],
                                                         weights=m.units[m.residential])),
            "housing_units": lambda m: float(m.units[m.residential].sum() * w(m)),
            "vacant_units": lambda m: float((m.units - m.occupied)[m.residential].clip(min=0).sum() * w(m)),
            "vacancy_rate": vacancy,
            "units_under_construction": lambda m: float((m.pipeline.sum() + m.pipeline_affordable.sum()) * w(m)),
            "affordable_units": lambda m: float(m.affordable_units.sum() * w(m)),
            "median_burden": burden_med,
            "share_cost_burdened": share_burdened,
            "share_severely_burdened": severe,
            "affordability_index": lambda m: float(1 - (share_burdened(m) or 0)),
            "relocation_rate": lambda m: float(m.moves / max(len(hh(m)), 1)),
            "displacement_rate": lambda m: float(m.displaced / max(len(hh(m)) + m.displaced_out_city, 1)),
            "displaced_households": lambda m: float(m.displaced * w(m)),
            "displaced_out_of_city": lambda m: float(m.displaced_out_city * w(m)),
            "in_migrants": lambda m: float(m.in_migrants * w(m)),
            "out_migrants": lambda m: float(m.out_migrants * w(m)),
            "unmet_inmigration": lambda m: float(m.unmet_inmigration * w(m)),
            "car_trips_daily": lambda m: float(getattr(m, "car_trips", 0) * 2 * w(m)),
            "traffic_demand_vkm": lambda m: float(sum(x.commute_km * 2 for x in employed(m) if x.mode == "car") * w(m)),
            "congestion_index": congestion,
            "avg_commute_km": commute_km,
            "avg_commute_min": commute_min,
            "mode_share_transit": mode_share("transit"),
            "mode_share_car": mode_share("car"),
            "mode_share_walk": mode_share("walk"),
            "transit_access_share": access_share,
            "business_count": lambda m: len(m.agents_by_type[BusinessAgent]),
            "business_openings": lambda m: m.openings,
            "business_closures": lambda m: m.closures,
            "employment": lambda m: float(len(employed(m)) * w(m)),
            "unemployment_rate": lambda m: float(1 - len(employed(m)) / max(len(wk(m)), 1)),
            "economic_activity": lambda m: float(sum(b.revenue for b in m.agents_by_type[BusinessAgent])),
            "gentrification_risk_mean": gent_mean,
            "high_risk_zones": gent_high,
        }

    def results(self) -> dict:
        df = self.datacollector.get_model_vars_dataframe()
        return {
            "params": self.params.to_dict(),
            "unit_weight": self.unit_weight,
            "yearly": df.to_dict(orient="records"),
            "zones": self.zone_history,
            "policies_applied": self.policy_summaries,
            "income_brackets": BRACKET_LABELS,
        }
