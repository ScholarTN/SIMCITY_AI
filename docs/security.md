# Security

This document lists the security controls in SimCity AI and the checks that were **actually executed**, with their results and dates. It is not a third-party audit or penetration test: it records what was tested and what remains open.

## Controls

| Area | Control | Where |
|---|---|---|
| Secrets | All configuration comes from environment variables (`SIMCITY_*`, `VITE_*`, optional `NYC_OPEN_DATA_APP_TOKEN`); `.env*` files are git-ignored and excluded from the Docker context and the release ZIP; `.env.example` documents every variable with no values | `backend/app/core/config.py`, `.gitignore`, `.dockerignore` |
| CORS | Only origins listed in `SIMCITY_CORS_ORIGINS`; methods GET/POST/DELETE; header Content-Type; no credentials | `backend/app/main.py` |
| Input validation | Strict Pydantic models (unknown fields rejected, numeric ranges, name character whitelist, hex job ids, intervention type enum) | `backend/app/core/schemas.py` |
| Geometry validation | Allowed geometry type per intervention, ≤ 500 vertices, finite coordinates, within NYC bounds, valid (no self-intersection), area 0.005–150 km², corridor ≥ 500 m | `backend/app/sim/policies.py` |
| Resource limits | 200–10,000 household agents, ≤ 10 years, ≤ 20 interventions per run, ≤ 2 concurrent and ≤ 4 queued jobs, request body ≤ 512 KB | `config.py`, `runner.py`, `main.py` |
| Rate limiting | Sliding window per client IP: 120 requests/min to the API, 10 simulation launches/min; `/api/health` exempt | `main.py` |
| SQL injection | SQLite accessed only with parameterised queries; identifiers never come from user input | `backend/app/core/db.py` |
| Error handling | Global handlers return `{error, message}` JSON; stack traces are logged server-side only | `main.py` |
| HTTP headers | `Content-Security-Policy` (default-src 'self', frame-ancestors 'none', Mapbox hosts only), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` | `main.py` |
| Static files / exports | SPA file serving resolves paths and refuses anything outside `frontend/dist`; export file names are generated server-side; export format restricted to `csv`/`pdf` | `main.py`, `routes.py` |
| Data privacy | Agents are synthetic, sampled from published aggregates; DOB permit downloads exclude owner names and contact fields | `data_pipeline/sources.py` |
| Container | Multi-stage build, runs as an unprivileged user (uid 10001), only `/app/var` writable, health check | `Dockerfile` |
| Frontend | No `dangerouslySetInnerHTML`; user-entered text (intervention and scenario names) is rendered only through React text nodes; the single Mapbox `setHTML` popup shows GTFS station names with `<`, `>` and `&` stripped; external links use `rel="noreferrer noopener"` | `frontend/src` |

## Checks executed (6 December 2026)

### 1. Dependency vulnerability scans

| Scan | Initial result | Action | Final result |
|---|---|---|---|
| `pip-audit -r requirements.txt -r requirements-dev.txt` | 20 known vulnerabilities: starlette 0.41.3 (several PYSEC-2026 advisories), requests 2.32.3, geopandas 1.0.1, pytest 8.3.4 | upgraded fastapi 0.115.6 → 0.165.2 (starlette 1.10.0), uvicorn → 0.55.0, requests → 2.34.2, geopandas → 1.2.1, shapely → 2.2.0, pyproj → 3.8.0, pyogrio → 0.13.0, pytest → 9.2.0, httpx → 0.29.0; replaced the deprecated FastAPI startup hook with a lifespan handler | **No known vulnerabilities found**; 43/43 backend tests pass |
| `npm audit` (frontend) | 9 vulnerabilities (2 critical: tinypool via vitest; high: react-router open redirect, postcss; moderate: vite/esbuild dev server) | upgraded react-router-dom 6.28 → 7.18.7, vite 5 → 8.4.1, @vitejs/plugin-react → 6.3.1, vitest 2 → 5.1.2, postcss → 8.5.34 | **found 0 vulnerabilities**; 14/14 frontend tests pass, type-check and production build succeed |

### 2. Static analysis — `bandit -r app data_pipeline validation security`

3,921 lines scanned: **0 high, 0 medium, 3 low**. All three are in the developer-only script `security/security_checks.py` (importing `subprocess` and calling `git ls-files` with a fixed argument list, no shell, no user input). Accepted.

### 3. Dynamic checks — `python -m security.security_checks`

28 checks with real HTTP requests against a running server (`--rate-limit 40`). Result: **28/28 passed**. Full evidence in `docs/security_check_results.json`.

| Check | Result |
|---|---|
| Security headers and CSP present | PASS |
| CORS: unknown origin refused, configured origin allowed | PASS |
| SQL injection in query parameter, policy name and zone id rejected; table intact afterwards | PASS |
| Polygon outside NYC, self-intersecting polygon, > 500 vertices, wrong geometry type, unknown type rejected | PASS |
| Agent-count, simulation-length and unknown-field limits enforced | PASS |
| Oversized body (600 KB) rejected with 413 | PASS |
| Malformed JSON, unknown job, unknown export return clean errors without stack traces | PASS |
| Export format restricted | PASS |
| Path traversal attempts (4 variants) do not leak files | PASS |
| No credentials or `.env` files tracked in git (pattern scan of all tracked files) | PASS |
| Rate limit returns 429; health check exempt | PASS |

### 4. Automated tests
`pytest`: 43 backend tests, including API validation and error-handling tests. `vitest`: 14 frontend tests, including API error states.

## Known gaps (not fixed in this prototype)

- **No authentication or authorisation.** Anyone who can reach the deployment can create interventions and runs (within resource limits). Add auth (e.g. OAuth/OIDC at a reverse proxy) before exposing it beyond a trusted audience.
- **Body-size limit uses `Content-Length`.** Chunked requests without that header are not pre-checked (FastAPI still parses them, and Pydantic limits field sizes). A reverse proxy limit (e.g. `client_max_body_size`) should be set in production.
- **In-memory rate limiter**, per process. Behind several instances use a shared store (Redis) or the platform's rate limiting.
- **CSP allows `'unsafe-inline'` styles** (needed by Mapbox GL and Radix UI inline styles); scripts are restricted to `'self'`.
- **SQLite** is suitable for a single instance; use PostgreSQL with least-privilege credentials for multi-user deployments.
- The dynamic checks are a regression suite, not a penetration test. No external penetration test has been performed.

## Reproducing the checks

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt bandit
pip-audit -r requirements.txt -r requirements-dev.txt
bandit -r app data_pipeline validation security
SIMCITY_RATE_LIMIT_PER_MINUTE=40 SIMCITY_DB_PATH=/tmp/sec.db PYTHONPATH=. uvicorn app.main:app --port 8001 &
PYTHONPATH=. python -m security.security_checks --base http://127.0.0.1:8001 --rate-limit 40
cd ../frontend && npm audit
```
