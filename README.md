# SimCity AI — Agent-Based Urban Planning Simulator for New York City

SimCity AI lets planners draw interventions on a real map of New York City (rezonings, upzoning, affordable housing, new transit stations and corridors, development restrictions) and simulate how **households, workers, businesses and landlords/developers** respond over 1–10 years. Results are compared against a baseline run from identical starting conditions, with every indicator labelled as *observed*, *simulated* or *estimated*.

**Live demo:** https://simcity-ai.onrender.com · API docs: https://simcity-ai.onrender.com/api/docs (Render free plan: the first visit after a quiet spell takes about a minute to wake up).

> **All projections are modelled scenarios, not guaranteed real-world outcomes.** See [Model validation](#10-model-validation) and [Limitations](#11-limitations).

![Overview dashboard](docs/screenshots/overview.png)

| Interactive city map (zoning, PLUTO) | Simulated rent change after interventions |
|---|---|
| ![City map](docs/screenshots/city-map.png) | ![Rent change](docs/screenshots/map-rent-change.png) |
| **Drawing an intervention** | **Scenario comparison** |
| ![Draw](docs/screenshots/map-draw-intervention.png) | ![Scenarios](docs/screenshots/scenarios.png) |

More screenshots: [analytics](docs/screenshots/analytics.png), [simulation control](docs/screenshots/simulation.png), [data sources](docs/screenshots/data-sources.png), [reports](docs/screenshots/reports.png), [gentrification risk map](docs/screenshots/map-gentrification.png).

---

## Contents
1. [Project introduction](#1-project-introduction) · 2. [Problem statement](#2-problem-statement) · 3. [Research objectives](#3-research-objectives) · 4. [Architecture](#4-architecture) · 5. [Technology stack](#5-technology-stack) · 6. [Dataset sources](#6-dataset-sources) · 7. [Data preprocessing](#7-data-preprocessing) · 8. [Agent behaviour](#8-agent-behaviour) · 9. [Simulation methodology](#9-simulation-methodology) · 10. [Model validation](#10-model-validation) · 11. [Limitations](#11-limitations) · 12. [Installation](#12-installation) · 13. [Environment variables](#13-environment-variables) · 14. [Running the backend](#14-running-the-backend) · 15. [Running the frontend](#15-running-the-frontend) · 16. [Running tests](#16-running-tests) · 17. [Docker instructions](#17-docker-instructions) · 18. [API documentation](#18-api-documentation) · 19. [GitHub repository](#19-github-repository) · 20. [Future improvements](#20-future-improvements)

---

## 1. Project introduction

SimCity AI is a research prototype that combines:

- a **real geospatial base** of NYC: 262 2020 Neighborhood Tabulation Areas (NTAs), PLUTO land use and zoning, ACS 2019–2023 population, income, rent and tenure, 496 subway stations from MTA GTFS;
- a **Mesa agent-based model** with household, worker, business and landlord/developer agents that make annual decisions on location, commuting, business survival and construction;
- a **policy engine**: eight intervention types drawn as polygons, lines or points that change zoning capacity, commercial space and the transit network inside the simulation;
- an **analytics layer** with documented indicators (housing, population, transport, economy, displacement) and a transparent gentrification risk index;
- a **React dashboard** (map, simulation control, analytics, scenario comparison, data provenance, CSV/PDF reports).

## 2. Problem statement

Land-use decisions interact: a rezoning adds housing capacity but can raise land values; a new subway line shortens commutes but can capitalise into rents and push out lower-income renters; removing industrial space can close businesses and shift jobs. Static impact studies analyse these effects one at a time. Planners lack an accessible tool that shows, on real city data, how such interventions could propagate through housing, transport and the local economy, and which neighbourhoods may face displacement pressure, while being explicit about uncertainty and assumptions.

## 3. Research objectives

1. Build a reproducible pipeline that turns public NYC datasets into a simulation-ready zone model with documented provenance.
2. Represent heterogeneous decision makers (households, workers, businesses, developers) whose interactions generate rents, construction, commuting, congestion and displacement.
3. Let users specify interventions geographically and measure their effects against a baseline with identical starting conditions.
4. Quantify uncertainty (Monte Carlo over seeds, sensitivity analysis) and test the model against held-out observations.
5. Present results transparently: observed vs. simulated data, metric definitions, limitations.

## 4. Architecture

```
                ┌──────────────────────────── data_pipeline ───────────────────────────┐
 Public APIs ──▶│ download.py → data/raw (+manifest, SHA-256)                          │
 (NYC Open Data,│ preprocess.py → data/processed: zones.geojson, zone_attributes.csv,  │
  Census, MTA,  │   adjacency, stations, subway lines, rent/pop/traffic/permit history, │
  Zillow)       │   provenance.json                                                    │
                └─────────────────────────────────────┬────────────────────────────────┘
                                                      ▼
┌──────────────── FastAPI (backend/app) ─────────────────────────────────────────────────┐
│ api/routes.py   /api/... (Pydantic schemas, OpenAPI)                                    │
│ sim/citydata.py  zones, graph, stations (GeoPandas, EPSG:32618)                          │
│ sim/model.py     SimCityModel (Mesa): agents, markets, transport, DataCollector          │
│ sim/agents.py    Household, Worker, Business, Landlord/Developer agents                  │
│ sim/policies.py  geometry validation + intervention effects                              │
│ sim/analytics.py, gentrification.py, metrics.py   indicators & comparisons               │
│ sim/runner.py    async job manager (thread pool; run/pause/resume/reset/progress)        │
│ core/db.py       SQLite (policies, scenarios, runs; GeoJSON → PostGIS-portable)          │
│ reports/export.py  CSV + PDF (reportlab) with methodology & limitations                  │
│ main.py          CORS, rate limits, security headers, error handling, serves the SPA     │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ JSON over HTTP
┌───────────────────────────────────────────▼────────────────────────────────────────────┐
│ React + TypeScript + Vite (frontend/src)                                                │
│ Overview · City Map (Mapbox GL JS + Draw) · Simulation · Analytics (Recharts) ·         │
│ Scenarios · Data Sources · Reports                                                      │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

In production a single container serves the built frontend and the API on one port.

## 5. Technology stack

| Layer | Technologies |
|---|---|
| Data & geospatial | Python 3.12/3.13, pandas, NumPy, GeoPandas 1.2, Shapely 2.2, pyproj, pyogrio, NetworkX, SciPy (sparse Dijkstra) |
| Simulation | Mesa 3.1 (agents, `DataCollector`, seeded RNG) |
| API | FastAPI 0.165, Pydantic 2, Uvicorn, SQLite, reportlab |
| Frontend | React 18, TypeScript 5, Vite 8, Tailwind CSS 3, shadcn/ui-style components on Radix UI, Mapbox GL JS 1.13 + Mapbox GL Draw, Recharts, Lucide icons, React Router 7 |
| Testing | pytest, httpx/TestClient; Vitest 5, React Testing Library; Playwright (end-to-end checks and screenshots) |
| Security tooling | pip-audit, npm audit, bandit, executable HTTP security checks |
| Deployment | Docker (multi-stage, non-root), docker-compose, Render blueprint (`render.yaml`), Railway config (`railway.json`), Vercel config for the dashboard (`frontend/vercel.json`), Infrlo/Procfile entry point (`main.py`, `Procfile`) |

Mapbox GL JS 1.13 is the last BSD-licensed release and needs no access token. Without `VITE_MAPBOX_TOKEN` the map uses a self-contained dark background (no third-party tiles); with a token it uses the Mapbox dark basemap.

## 6. Dataset sources

All data are downloaded by `backend/data_pipeline/download.py` from the publishers. Status, record counts and download times are in `data/processed/provenance.json` and on the **Data Sources** page.

| Dataset | Publisher | Use | Status | Licence |
|---|---|---|---|---|
| 2020 Census Tracts (63ge-mke6) | NYC Dept. of City Planning | zones, crosswalk | processed (2,325 tracts) | NYC Open Data terms |
| 2020 NTAs (9nt8-h7nd) | NYC DCP | simulation zones | processed (262) | NYC Open Data terms |
| PLUTO (64uk-42ks), aggregated by tract (3 queries) | NYC DCP | units, floor area by use, land use, zoning, assessed value | processed (2,322 tracts) | NYC Open Data terms |
| ACS 2019–2023 5-year B01003, B19013, B25064, B25003 | U.S. Census Bureau | population, income, rent, tenure | processed (2,325 tracts each) | public domain |
| Zillow Observed Rent Index (ZIP) | Zillow Research | rent history (validation) | processed (155 ZIPs) | Zillow terms, attribution |
| MODZCTA | NYC DOHMH | ZIP→zone crosswalk | processed (184) | public |
| MTA NYC Subway GTFS | MTA | stations, service frequency, line shapes | processed (496 stations) | MTA data feed agreement |
| Automated Traffic Volume Counts (7ym2-wayt) | NYC DOT | traffic validation | processed (848 segments) | NYC Open Data terms |
| DOB NOW Build Approved Permits (rbx6-tga4) | NYC DOB | construction validation | processed (18,691 permits; no owner fields) | NYC Open Data terms |
| County population estimates (Vintage 2019, 2024) | Census Bureau PEP | population history (validation) | processed (5 counties) | public domain |
| OpenStreetMap POIs and roads (Overpass/Geofabrik) | OSM contributors | optional amenities, road network | **unavailable** — connections were refused upstream from the build environment; proxies documented | ODbL |

Raw files are not committed (size and licence terms); the pipeline reproduces them.

## 7. Data preprocessing

`python -m data_pipeline.preprocess` (≈ 7 s) produces the processed layer:

- **CRS**: inputs in EPSG:4326 (or EPSG:2263 for DOT WKT) are projected to **EPSG:32618** for all distances, areas and buffers; display files are written in WGS84 and simplified to 25 m.
- **Joins**: ACS and PLUTO are keyed by 2020 tract GEOID and aggregated to NTAs with the official tract→NTA crosswalk (sums for counts; occupied-unit-weighted income; renter-weighted rent). ZORI ZIP series are allocated to NTAs by area overlap with MODZCTA polygons; traffic segments and permits by spatial join.
- **Cleaning**: ACS sentinel values (−666666666 etc.) become missing; geometries are repaired; non-residential NTAs (parks, airports, cemeteries) are flagged.
- **Missing data**: recorded per field in `provenance.json`; borough-median imputation exists for zone income/rent with explicit flags (0 zones needed it with current data). Observations are never invented.
- **Derived indicators** (flagged as estimates): residential capacity from zoning FAR, jobs from floor area per worker, transit access (800 m station buffers, GTFS departures), zone adjacency graph.

## 8. Agent behaviour

| Agent | Decides | Key attributes |
|---|---|---|
| **Household** | stay, voluntarily relocate, forced search when cost burden exceeds tolerance, leave the city if nothing affordable (displacement) | income, size, tenure, housing & transit preferences, housing cost, tolerated burden |
| **Worker** | job search (accessibility-weighted), commute mode (walk / car / transit by generalised cost) | employer, car availability, commute tolerance |
| **Business** | revenue from local market potential, costs incl. commercial rent; close after 2 loss years, expand when profitable, new entries where demand exceeds supply | category (retail, office, industrial, services), capacity, space |
| **Landlord / developer** (one per zone) | rent adjustment from vacancy and unmet demand, construction when feasible and permitted, affordable set-aside | units, capacity, pipeline, rent, value |

Households choose among sampled vacant zones with a utility combining cost burden, commute time, transit access, amenities, density preference and zone constants calibrated to the base year. Details: [`docs/methodology.md`](docs/methodology.md).

## 9. Simulation methodology

- **Initialisation** from 2023 data (ACS 2019–2023). Each household agent represents ≈ 3.31 M / N real households (ACS occupied units) (N = 200–10,000).
- **Annual steps** (1–10 years): policies applied in year 1 → households → workers & mode choice → traffic assignment & congestion (BPR) → businesses → landlords/developers → migration → indicators (`DataCollector`, ~45 citywide and ~30 zone indicators per year).
- **Reproducibility**: deterministic seeds; baseline and intervention runs with the same seed start from identical states (checked by the API).
- **Jobs** run asynchronously with progress, pause/resume/reset, and persisted results.
- **Gentrification risk index**: weighted combination of rent growth, value growth, income change, affordability loss, displacement and composition change, each measured relative to the citywide trend; weights adjustable; components exposed.

Full description: [`docs/methodology.md`](docs/methodology.md).

## 10. Model validation

[`docs/model_validation.md`](docs/model_validation.md) is generated by `backend/validation/validate.py` (20 seeds × 2,000 agents). The model never reads the observations used for testing.

| Check | Result |
|---|---|
| Rent drift: calibration ZORI 2015–19 → validation 2021–23 → test 2024–25 | drift 3.0%/yr chosen on validation; citywide 2023→24 growth simulated 3.3% vs observed 5.1% (under-predicts post-pandemic rent growth) |
| Zone rent growth 2023→2024 (173 zones, held-out) | ABM MAE 3.1 pp, RMSE 4.5 pp, Spearman 0.32; uniform drift 3.2 pp; **persistence baseline better (2.5 pp)** |
| Borough population growth 2023→24 (PEP, held-out) | ABM MAE 1.7 pp; **zero-growth baseline better (1.0 pp)** |
| Traffic intensity vs NYC DOT counts | Spearman 0.24 (weak) |
| Development vs DOB foundation permits | Spearman 0.29, 5/20 top zones shared (weak) |
| Monte Carlo (20 seeds), LIC rezoning + transit corridor | significant effects on housing units (+59.6k, CI ±2.4k), avg rent (−$49, CI ±$8), cost-burden share (−1.2 pp), gentrification risk (+0.007); population, displacement, commute, congestion, employment effects not distinguishable from noise |
| Sensitivity (±50%) | rent drift, development rate and population growth drive rents; elasticity and mobility drive displacement |

Interpretation: the model is useful for comparing scenarios under identical assumptions; it is **not** validated for point forecasts of individual neighbourhoods.

### Tolerance accuracy and the machine-learning rent-pressure classifier

`backend/ml/abm_hit_rate.py` reports the share of neighbourhoods whose simulated rent growth falls within a fixed tolerance of the observed Zillow growth (tolerances set in advance). One year ahead (2023→24, 173 zones): **81.5% within ±5 pp** and 63.6% within ±3 pp, against 76.9% / 56.6% for uniform drift and 89.0% / 76.3% for persistence.

`backend/ml/train_rent_pressure.py` trains a supervised classifier (scikit-learn) that predicts whether a neighbourhood's next-year rent growth is above the citywide median, from 21 features known at the end of the prior year. The split is by time: train 2019–22, validate 2023, test 2024–25. Logistic regression, random forest and gradient boosting are compared; hyper-parameters are chosen on 2023 only.

| Model (test 2024–25, 312 zone-years) | Accuracy | F1 | ROC-AUC |
|---|---|---|---|
| Logistic regression | 57.1% | 0.562 | 0.628 |
| Random forest | 56.7% | 0.667 | 0.699 |
| Gradient boosting | 65.1% | 0.689 | 0.702 |
| Persistence rule (last year's ranking) | 70.2% | — | — |
| Majority class | 51.6% | — | — |

Gradient boosting scores 80.8% on 2024 but 50.3% on 2025; no model yet beats the persistence rule. Full log: `docs/ml/training_log.txt`; results: `docs/ml/rent_pressure_results.json`.

## 11. Limitations

Key points (full list in [`docs/limitations.md`](docs/limitations.md)): ACS 5-year base mixes vintages; OSM unavailable (road capacity proxied); jobs estimated from floor area; rent regulation, NYCHA and evictions simplified; only resident commute trips modelled; behavioural parameters are assumptions with limited calibration; zone-level results are noisy at low agent counts; the gentrification index is an estimated risk indicator, not evidence of displacement; no authentication in the prototype.

## 12. Installation

Requirements: Python 3.12+ (tested 3.12 in Docker, 3.13 locally), Node.js 20.19+ (tested 22), Git.

```bash
git clone https://github.com/scholartn/simcity_ai.git
cd simcity_ai
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
cd frontend && npm ci && cd ..
cp .env.example .env    # optional; defaults work for local use
```

The processed data (`data/processed/`, 1.5 MB) are included, so the app runs without downloading. To rebuild them from the sources:

```bash
cd backend
PYTHONPATH=. python -m data_pipeline.download      # ~120 MB into data/raw (add --force to refresh)
PYTHONPATH=. python -m data_pipeline.preprocess
```

## 13. Environment variables

All optional; see [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `SIMCITY_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | allowed browser origins |
| `SIMCITY_DATA_DIR` / `SIMCITY_DB_PATH` / `SIMCITY_EXPORT_DIR` | `data/processed`, `data/simcity.db`, `data/exports` | storage locations |
| `SIMCITY_FRONTEND_DIST` | `frontend/dist` | built SPA served by FastAPI if present |
| `SIMCITY_MAX_AGENTS` / `SIMCITY_MIN_AGENTS` / `SIMCITY_MAX_YEARS` | 10000 / 200 / 10 | simulation limits |
| `SIMCITY_MAX_CONCURRENT_JOBS` / `SIMCITY_MAX_QUEUED_JOBS` | 2 / 4 | job limits |
| `SIMCITY_RATE_LIMIT_PER_MINUTE` / `SIMCITY_SIM_RATE_LIMIT_PER_MINUTE` | 120 / 10 | per-IP rate limits |
| `SIMCITY_MAX_POLICIES_PER_RUN` / `SIMCITY_MAX_POLYGON_VERTICES` | 20 / 500 | intervention limits |
| `NYC_OPEN_DATA_APP_TOKEN` | – | optional Socrata token for the download script |
| `VITE_API_BASE` | – (same origin) | API base URL for a separately hosted frontend |
| `VITE_MAPBOX_TOKEN` | – | optional Mapbox basemap token (build time) |

## 14. Running the backend

```bash
cd backend
PYTHONPATH=. uvicorn app.main:app --reload --port 8000
```

API: http://localhost:8000/api · Swagger UI: http://localhost:8000/api/docs · ReDoc: http://localhost:8000/api/redoc. If `frontend/dist` exists (after `npm run build`), the dashboard is also served at http://localhost:8000.

## 15. Running the frontend

```bash
cd frontend
npm run dev          # http://localhost:5173 (proxies /api to http://127.0.0.1:8000)
npm run build        # production build into frontend/dist
```

Typical workflow: **Simulation** → run a baseline (save as scenario) → **City Map** → choose an intervention type, draw it, save → tick it → *Simulate selected interventions* → run with the same seed → **Scenarios** to compare → **Reports** to export CSV/PDF.

## 16. Running tests

```bash
cd backend && PYTHONPATH=. pytest -q            # 43 tests: data pipeline, geospatial, simulation, API
cd frontend && npm test                          # 14 tests: dashboard, map controls, simulation controls,
                                                 #   scenario selection, analytics, error states
cd backend && PYTHONPATH=. python -m validation.validate      # model validation report (~7 min)
```

Security checks: see [`docs/security.md`](docs/security.md).

## 17. Docker instructions

```bash
docker build -t simcity-ai .
docker run -p 8000:8000 simcity-ai            # http://localhost:8000
# or
docker compose up --build                     # persists runs in a named volume
```

The image builds the frontend, installs the API, runs as a non-root user and exposes a health check (`/api/health`). It honours `PORT`, so it runs unchanged on platforms such as Render.

**Render**: `render.yaml` is a Blueprint. In the Render dashboard choose *New → Blueprint*, connect this repository and apply; set `SIMCITY_CORS_ORIGINS` to the service URL. The Starter plan or larger is recommended (10,000-agent runs need more than 512 MB).

**Railway**: `railway.json` tells Railway to build the `Dockerfile` and to wait for `/api/health` before switching traffic.
1. In Railway choose *New Project → Deploy from GitHub repo* and pick this repository and branch (or run `railway up` from the repository root with the Railway CLI).
2. Under *Settings → Networking* click *Generate Domain*. Railway sets `PORT`; the image listens on it.
3. Optional variables: `SIMCITY_CORS_ORIGINS` (only needed if another site calls the API; the dashboard itself is same-origin), `SIMCITY_MAX_CONCURRENT_JOBS=1` on small plans, and `VITE_MAPBOX_TOKEN` for the Mapbox basemap (a build-time variable).
4. Saved scenarios live in `/app/var` and are lost on redeploy unless you attach a volume at `/app/var`. Railway mounts volumes as root, so with a volume also set `RAILWAY_RUN_UID=0`.

**Infrlo (single platform, no Docker)**: Infrlo builds Python apps straight from GitHub. The repository root has what its Python detection needs: `requirements.txt` (installs `backend/requirements.txt`), `main.py` (exposes the FastAPI `app`), a `Procfile` and `.python-version`. The dashboard is committed prebuilt in `frontend/dist`, so no Node.js build is needed; the API serves it on the same URL.
1. In Infrlo choose *Deploy*, pick this repository and branch `claude/elegant-gauss-26teth`.
2. If it asks for a start command: `uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`.
3. Environment variables: `SIMCITY_ENV=production`, `SIMCITY_MAX_CONCURRENT_JOBS=1` (recommended on the free plan). `SIMCITY_CORS_ORIGINS` is not needed because the dashboard is same-origin.
4. Health check path, if asked: `/api/health`.
Measured locally: the server idles at about 190 MB and a 10,000-household, 5-year run peaks at about 270 MB, inside the free plan's 512 MB. With 0.1 vCPU expect runs to take roughly ten times longer than on a desktop (a 5,000-household run took 5 s here). Saved runs and scenarios are in `data/simcity.db` and are lost when the app is rebuilt unless the platform offers persistent storage.
After changing the frontend, rebuild and commit `frontend/dist` (`cd frontend && npm run build`).

**Vercel (dashboard only)**: Vercel runs short-lived serverless functions, which cannot hold the simulator's background jobs, in-memory job state or SQLite file. So host the dashboard on Vercel and the API on Railway, Render or any Docker host. `frontend/vercel.json` configures the Vite build, single-page-app routing and security headers.
1. Deploy the API first (Docker, as above) and note its URL, e.g. `https://simcity-api.up.railway.app`.
2. In Vercel choose *Add New → Project*, import this repository and branch, and set **Root Directory** to `frontend`.
3. Add the environment variable `VITE_API_BASE` = the API URL (no trailing slash), and optionally `VITE_MAPBOX_TOKEN`. Deploy.
4. On the API service set `SIMCITY_CORS_ORIGINS` to the Vercel URL (e.g. `https://simcity-ai.vercel.app`; comma-separate several, such as preview URLs) and redeploy it.


## 18. API documentation

Interactive OpenAPI docs are served at `/api/docs`. Main endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness, zones loaded, active jobs |
| GET | `/api/data/status` | dataset provenance and processing status |
| GET | `/api/geospatial/zones` | NTA polygons with observed attributes (GeoJSON) |
| GET | `/api/geospatial/layers`, `/api/geospatial/layers/{stations\|subway_lines}` | layer catalogue, transit layers |
| GET | `/api/geospatial/zone-metrics?job_id&year` | simulated zone indicators for map layers |
| GET | `/api/policies/types` | intervention catalogue with parameter ranges |
| POST / GET / DELETE | `/api/policies` | create (validated geometry), list, delete interventions |
| POST | `/api/simulation/run` | start a run (202, async) |
| POST | `/api/simulation/pause` · `/resume` · `/reset` | control a run |
| GET | `/api/simulation/status` · `/runs` · `/results` | progress, run history, full results |
| GET | `/api/analytics/overview` · `/housing` · `/transport` · `/gentrification` · `/metrics` | indicators and definitions |
| POST / GET | `/api/scenarios` | save (and run) scenarios, list |
| GET | `/api/scenarios/compare?baseline&intervention` | yearly series, final differences, zone differences |
| GET | `/api/reports/export?job_id&format=csv\|pdf[&compare_to]` | downloadable reports |

Errors are JSON `{"error", "message", "details"?}`, never stack traces.

## 19. GitHub repository

https://github.com/scholartn/simcity_ai (development branch `claude/elegant-gauss-26teth`).

```
backend/   app/ (api, core, sim, reports), data_pipeline/, validation/, security/, tests/
frontend/  src/ (pages, components, lib, __tests__)
data/      processed/ (committed), raw/ (git-ignored)
docs/      methodology, model validation, limitations, security, screenshots
Dockerfile · docker-compose.yml · render.yaml · .env.example
```

## 20. Future improvements

- Integrate OpenStreetMap roads and POIs (and LEHD LODES jobs/commute flows) when available; street-level car network and schedule-based transit routing.
- Explicit rent-stabilised and public-housing stock; eviction filings for displacement calibration.
- Lot-level development feasibility from PLUTO and zoning text; construction timelines.
- Bayesian / ABC calibration of behavioural parameters on 2010–2019 data with held-out years.
- Redis/Celery job queue, PostgreSQL/PostGIS, authentication and per-user workspaces.
- Side-by-side scenario maps and uncertainty bands in the dashboard; multi-seed runs from the UI.

---

Data © their publishers (NYC Open Data, U.S. Census Bureau, MTA, Zillow Research). SimCity AI is an independent research prototype; it is not affiliated with, or endorsed by, any of them.
