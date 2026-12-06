# Methodology

SimCity AI is a geospatial agent-based model (ABM) of New York City. It starts from public data describing the city in 2019–2023 and simulates how households, workers, businesses and landlords/developers respond, year by year, to market conditions and to planning interventions drawn on a map. This document describes what the model does; `docs/model_validation.md` reports how well it does it and `docs/limitations.md` what it cannot do.

Everything described here is implemented in `backend/data_pipeline/` (data) and `backend/app/sim/` (model).

## 1. Spatial framework

| Item | Choice | Reason |
|---|---|---|
| Simulation zones | 262 **2020 Neighborhood Tabulation Areas (NTAs)**, 198 of them residential | NYC's official neighbourhood geography; nests 2020 census tracts exactly, so ACS and PLUTO aggregate without areal interpolation |
| Metric CRS | **EPSG:32618** (UTM 18N) for all distances, areas and buffers; EPSG:2263 for DOT WKT inputs | Planar metres; WGS84 (EPSG:4326) is used only for display |
| Zone graph | NetworkX adjacency (30 m buffered touches), plus bridge links to islands | Basis for road-network travel times |
| Residential flag | population ≥ 500 and > 100 residential units | Parks, airports and cemeteries are kept as zones but receive no households |

Geometries are repaired on load (`make_valid().buffer(0)`) and simplified to 25 m for the browser only.

## 2. Data and preprocessing

The pipeline (`python -m data_pipeline.download`, then `python -m data_pipeline.preprocess`) downloads public data into `data/raw/` (not committed) and writes `data/processed/` plus `provenance.json`, which records for every dataset: source organisation, URL, licence, download time, SHA-256, raw and processed record counts, missing values, imputation and processing status. The Data Sources page displays this file.

| Input | Used for |
|---|---|
| 2020 census tracts and NTAs (NYC DCP) | zones, tract→NTA crosswalk |
| PLUTO (NYC DCP), aggregated by tract with SoQL | residential units, built floor area by use, lot area by land use and zoning district, assessed value |
| ACS 2019–2023 5-year (Census Bureau) B01003, B19013, B25064, B25003 | population, median household income, median gross rent, tenure |
| MTA subway GTFS | 496 stations (parent stops), service frequency, line shapes |
| Zillow ZORI (ZIP) + MODZCTA crosswalk | **validation only**: observed rent history 2015–2026 |
| Census PEP county estimates (2010–2024) | **validation only**: observed population history |
| NYC DOT automated traffic counts (2018+) | **validation only**: observed traffic intensity |
| DOB NOW permits (foundation, earthwork, demolition) | **validation only**: observed construction activity |

Aggregation rules: population and units are summed; median income is the occupied-unit-weighted mean of tract medians; median rent is the renter-unit-weighted mean of tract medians (both are approximations of the NTA median). ACS sentinel values (e.g. −666666666) are converted to missing. Missing NTA medians would be imputed with the borough median and flagged (`median_income_imputed`, `median_rent_imputed`); with the current data no zone required imputation. No observation is invented: where a source is unavailable (OpenStreetMap downloads failed from the build environment) the dependent indicator uses a documented proxy and the source is shown as *unavailable*.

Derived indicators (all flagged as derived in the provenance file):

- **Residential capacity** — existing units scaled by the ratio of permitted to built residential floor area (zoning district FAR table).
- **Estimated jobs** — PLUTO floor area divided by space-per-worker: office 250 sq ft, retail 550, other commercial 600, industrial 1,000.
- **Transit access** — share of population within 800 m of a station and service-weighted departures.

## 3. Agents

Agents are Mesa 3 agents; each run is reproducible from its seed (`mesa.Model(seed=…)` plus a NumPy generator derived from it). Each household agent represents `unit_weight` real households (ACS occupied units ÷ number of household agents; ≈1,100 at 3,000 agents). Household incomes grow each year by economic growth + half of wage inflation + noise.

### Households
Attributes: zone, income (log-normal around the zone's ACS median), size, tenure (renter/owner from ACS shares), housing preference (urban/space), transit preference, housing cost, maximum tolerated cost burden, workers.

Each year a household
1. updates its housing cost with its zone's rent change (market renters pass through 75%; owners 30% plus 1% for taxes and maintenance; affordable-unit tenants pay 30% of income);
2. is **forced** to search if it is a market-rate renter whose burden exceeds its tolerance (initial tolerance = max(base, current burden + 8 pp), so the base year is not an artificial crisis);
3. otherwise searches **voluntarily** with probability `base_mobility × relocation_sensitivity` (10%/yr by default);
4. evaluates up to 15 vacant zones, sampled in proportion to vacancies, with the utility

   `U = −4·max(burden − 0.25, 0) − 1.2·commute_h + 0.8·transit_pref·access + 0.3·ln(1 + amenity) ± 0.3·density + new-development bonus + ASC_zone + ε`, ε ~ Gumbel(0, 0.1)

   and moves if the gain exceeds `move_threshold` (forced searchers must find a unit within their tolerance);
5. if a forced searcher finds nothing affordable it is **displaced out of the city**; this is counted as displacement.

**Zone constants (ASCs)** absorb unobserved zone qualities. They are calibrated at initialisation so that, under base-year conditions, the expected number of voluntary movers entering each zone equals the number leaving it, i.e. the observed ACS household distribution is a steady state. They use base-year data only and are held fixed afterwards, so policy effects are not absorbed.

Migration: each year 3% of households leave the city for non-housing reasons; `3% + population_growth` arrive. Arrivals draw incomes from the current distribution (+5% median uplift) and must find an affordable vacancy; otherwise the arrival does not happen (recorded as unmet in-migration demand).

### Workers
Employed household members. Job search picks a work zone with probability ∝ free job capacity × exp(−travel time / commute tolerance), with 30% frictional failure per year for job seekers. Mode choice compares walk (< 1.6 km), car (congested car time + parking penalty, only if a car is available) and transit (GTFS-based time, weighted by transit preference) generalised costs.

### Businesses
Retail, office, industrial and service establishments placed from PLUTO floor area. Revenue follows local market potential (resident spending within reach, discounted by distance) with an elasticity of 0.8, economic growth and noise; costs include wage inflation and commercial rent. A business closes after two consecutive years with margin < −3%, expands when margin > 12% and space is free, and new businesses enter where potential exceeds supply. Industrial businesses whose floor area is rezoned away close with a probability equal to the share of space lost.

### Landlords / developers
One aggregate agent per zone:

- **Rent**: `g = rent_inflation + elasticity · (demand_ratio − 1) + access_capitalization · Δaccess`, clipped to [−8%, +20%], with `demand_ratio = (occupied + 0.5 · unmet applications) / (units · (1 − target_vacancy))`.
- **Development**: if the capitalised value of a new unit (rent × 1.35 × 12 × 65% / cap rate) exceeds construction cost and demand ≥ 0.97, it builds `housing_development_rate × units × pressure`, limited by zoning capacity; entitlements created by rezoning are built out faster (`rezoning_buildout_rate`). `affordable_share` of new units are income-restricted (≤ 60% AMI, rent = 30% of income). Completed units enter the stock the following year.

## 4. Transport

- **Car**: zone-graph shortest paths (SciPy Dijkstra) with BPR-style congestion, `speed = 28 km/h / (1 + 0.15 (v/c)^4)`. Car commute trips are assigned to shortest paths; zone volume / capacity is smoothed by the method of successive averages. Road capacity is proxied by √area × (1 − 0.7 × open-space share) because OSM road data were unavailable, and scaled so the base-year mean v/c is 0.85.
- **Transit**: walk to and from the nearest station (80 m/min, capped at 30 min), a 4-minute average wait (reduced by the `transportation_investment` assumption), and in-vehicle travel along the zone graph at 25 km/h where a zone has rail within 1.2 km and 12 km/h (bus) otherwise, plus faster links created by corridor and station interventions.
- The model equilibrates travel times, congestion and mode choice four times before the start year.

## 5. Interventions

Interventions are drawn on the map (polygon, line or point) or chosen by zone, validated server-side (geometry type, ≤ 500 vertices, within NYC bounds, valid, area 0.005–150 km², corridor ≥ 500 m) and applied at the start of year 1 to every zone they overlap (by area share):

| Type | Effect in the model |
|---|---|
| Residential rezoning | + residential capacity and entitlements |
| Industrial → residential | industrial floor area removed (industrial businesses at risk), + residential capacity, non-residential zones activated |
| Mixed-use development | + commercial space and job capacity, + residential capacity |
| Commercial development | + commercial space and job capacity |
| Upzoning (FAR increase) | + capacity proportional to the FAR change |
| Affordable housing | income-restricted units added to the pipeline |
| Development restriction | capacity frozen at the existing stock |
| Transit station / corridor | new stations (corridor: every `spacing` m), transit links, higher access → time savings, rent capitalisation, mode shift |

## 6. Outputs and indicators

The model records ~45 citywide indicators per year (Mesa `DataCollector`) and a full zone table per year. Every indicator has a definition, method, unit and limitations in `backend/app/sim/metrics.py`, served at `/api/analytics/metrics` and shown on the Analytics page. Observed inputs are labelled *observed*, model outputs *simulated*, derived quantities *estimated*.

### Gentrification risk index
A transparent composite in [0, 1] per zone, computed relative to the **citywide** change so general inflation does not raise everyone's score:

| Component | Measure (zone change minus citywide change since start) | Saturates at | Default weight |
|---|---|---|---|
| Rent growth | relative rent change | +15% | 0.25 |
| Property value growth | relative value change | +15% | 0.10 |
| Income change | relative mean-income change | +20% | 0.15 |
| Affordability loss | increase in share cost-burdened | +10 pp | 0.20 |
| Displacement | cumulative displaced share | 5% | 0.20 |
| Composition change | increase in high-income share | +10 pp | 0.10 |

Each component is scaled linearly to [0, 1] at its threshold; the index is the weighted mean. Levels: low < 0.25 ≤ moderate < 0.5 ≤ high. Users can change the weights (Analytics → Displacement); every component is exposed in the API and exports. It is an **estimated risk indicator**, not evidence that gentrification or displacement occurred.

## 7. Scenarios, reproducibility and comparison

A scenario stores parameters (seed, agents, years, assumptions) and intervention ids. Runs execute asynchronously (thread pool, at most `SIMCITY_MAX_CONCURRENT_JOBS`), can be paused, resumed or reset, and persist their results in SQLite. Two scenarios with the same seed, agents and assumptions start from an identical state (verified by the API, `identical_starting_conditions`), so their differences come from the interventions plus divergence of the stochastic paths afterwards. The validation report quantifies that seed noise with Monte Carlo runs; scenario differences smaller than the reported confidence intervals should not be interpreted.

## 8. Default parameters

| Parameter | Default | Basis |
|---|---|---|
| rent_inflation | 3.0%/yr | ZORI 2015–2019 mean 2.8%; chosen on the 2021–23 validation window (see validation report) |
| rental_price_elasticity | 0.6 | assumption; sensitivity tested |
| population_growth | 0.4%/yr | assumption close to long-run PEP trend |
| economic_growth / wage_inflation | 2.0% / 2.5% | assumption |
| housing_development_rate | 1.2% of stock/yr at full pressure | NYC completions ≈ 0.7–1% of stock per year |
| construction_cost_per_unit | $380,000 | assumption (NYC hard + soft costs) |
| cap_rate | 5% | assumption |
| affordable_share | 20% | inclusionary-housing order of magnitude |
| base_mobility | 10%/yr | ACS: ≈ 9–11% of NYC households moved in the past year |
| target_vacancy | 3.5% | NYC HVS rental vacancy ≈ 1.4–4.5% |
| access_capitalization | 0.25 | assumption; sensitivity tested |
| renter_passthrough | 0.75 | rent regulation dampens pass-through for sitting tenants |

All parameters can be changed in the Simulation panel within validated ranges (`backend/app/core/schemas.py`).
