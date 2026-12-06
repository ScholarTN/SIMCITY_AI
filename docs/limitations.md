# Limitations

SimCity AI produces **modelled scenarios, not forecasts**. Read results as "what this set of assumptions implies relative to a baseline run with the same assumptions", never as predictions for a particular neighbourhood or year. The validation report (`docs/model_validation.md`) quantifies several of the points below.

## Data

- **Base year mixes vintages.** ACS 2019–2023 5-year estimates describe an average over five years, not 2023; PLUTO and GTFS are current releases. Zone values carry ACS margins of error, which the model does not propagate.
- **Medians are approximated.** NTA median income and rent are weighted means of tract medians, not true medians.
- **OpenStreetMap was unavailable** from the build environment (downloads were refused upstream). Road capacity is therefore proxied by zone area and open-space share, and points of interest by PLUTO commercial floor area. Both are labelled as estimates.
- **Jobs are estimated** from floor area and space-per-worker ratios, not from employment records (LEHD LODES would be better; not integrated).
- **ZORI covers only part of the city** (about 170–240 of 262 zones depending on the year, mostly higher-rent areas) and measures asking rents for new leases, whereas the model uses ACS gross rents paid by all renters. Only growth rates are compared.
- Raw downloads are not redistributed in the repository (size and licence terms); they are reproducible with the download script, but upstream datasets may change or be revised.

## Model structure

- **Agent sampling noise.** Each household agent stands for ~300–16,000 real households depending on the agent count. Zone-level results for small zones are noisy, especially below 5,000 agents. Use the Monte Carlo intervals in the validation report and compare scenarios with the same seed.
- **Rent regulation is simplified.** About half of NYC rentals are rent-stabilised; the model represents regulation only through partial pass-through of market rent changes to sitting tenants (`renter_passthrough`). Public housing (NYCHA), vouchers and legal eviction processes are not modelled explicitly.
- **Displacement is a model outcome**, defined as a renter whose burden exceeds tolerance and who cannot find an affordable unit. It is not calibrated against eviction or displacement records.
- **The housing market is zone-level.** There is one aggregate landlord/developer per zone; unit types, building ages, condominium/co-op markets and lot-level feasibility are not represented.
- **Transport is simplified.** Only commute trips by residents are modelled (no freight, through-traffic, non-work trips or regional commuters), on a zone-adjacency network, not a street or schedule-based transit network. Congestion is a relative index, not a traffic forecast.
- **Businesses are coarse.** Four categories, stylised revenue and cost functions; no supply chains or sector-specific shocks.
- **Behavioural parameters are assumptions.** Elasticities, mobility, utility weights and development rules come from literature-informed defaults and limited calibration (rent drift on ZORI 2015–2019/2021–2023, zone constants on the base year). The sensitivity analysis shows which parameters drive which outputs.
- **No macro shocks.** Recessions, pandemics, interest-rate changes and federal policy are not modelled; the 2020–2021 period was excluded from calibration for this reason.
- **Interventions are stylised.** A rezoning changes capacity; it does not model the ULURP process, timing, community benefits agreements, or environmental review. Construction responds to feasibility within one to a few years, faster than real projects.

## Validation results to keep in mind

- At the zone level the model does **not** beat simple persistence baselines for short-term rent growth (see the validation report). Its value is in comparing scenarios under identical assumptions, not in predicting which neighbourhood's rent will rise most next year.
- Agreement with external traffic counts and permit locations is weak (rank correlations are reported). These modules should be read as directional.

## Gentrification risk index

The index is an **estimated risk indicator** built from simulated changes relative to the citywide trend, with user-adjustable weights. It does not measure gentrification, does not identify individuals, and should not be used to target or label communities. Thresholds and weights are judgement calls documented in `docs/methodology.md`.

## Ethics and responsible use

- Agents are synthetic; no personal data are used or stored. Agent attributes are sampled from published aggregates.
- Results should not be used as the sole basis for decisions affecting residents. Combine them with local knowledge, community engagement and established planning analysis.
- Demographic composition is represented only by income; the model does not represent race or ethnicity and cannot assess fair-housing impacts.

## Software

- Jobs run in-process (thread pool); results persist in SQLite but a server restart cancels running jobs. For multi-user production use, move jobs to a queue (e.g. Redis + RQ/Celery) and the database to PostgreSQL/PostGIS (the schema stores GeoJSON so it ports directly).
- The rate limiter is in-memory and per process; behind several instances use a shared store.
- No authentication: the prototype is single-tenant. Anyone who can reach the URL can create policies and runs (within resource limits).
