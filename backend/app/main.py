"""FastAPI application entry point."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core import db
from app.core.config import settings
from app.sim.citydata import load_city

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("simcity")

@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    load_city()  # warm the geographic cache
    log.info("SimCity AI ready: %d zones loaded", load_city().n)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="SimCity AI API",
    version="1.0.0",
    description="Agent-based urban planning simulator for New York City. All projections are modelled scenarios, "
                "not guaranteed real-world outcomes.",
    docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"])


# ---------------------------------------------------------------- rate limiting
class RateLimiter:
    """Sliding-window limiter per client IP (in-memory; use Redis for multi-instance deployments)."""

    def __init__(self) -> None:
        self.hits: dict[tuple[str, str], deque] = defaultdict(deque)

    def allow(self, key: tuple[str, str], limit: int, window: float = 60.0) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


limiter = RateLimiter()
SIM_PATHS = {"/api/simulation/run", "/api/scenarios"}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob: https://api.mapbox.com https://*.tiles.mapbox.com; "
       "connect-src 'self' https://api.mapbox.com https://*.tiles.mapbox.com "
       "https://events.mapbox.com; worker-src blob:; child-src blob:; font-src 'self' data:; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.middleware("http")
async def security_and_limits(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api") and path != "/api/health":
        ip = request.client.host if request.client else "unknown"
        if not limiter.allow((ip, "all"), settings.rate_limit_per_minute):
            return JSONResponse({"error": "rate_limited", "message": "too many requests"}, status_code=429)
        if request.method == "POST" and path in SIM_PATHS and \
                not limiter.allow((ip, "sim"), settings.sim_rate_limit_per_minute):
            return JSONResponse({"error": "rate_limited", "message": "too many simulation requests"}, status_code=429)
    if request.method == "POST":
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > 512_000:
            return JSONResponse({"error": "payload_too_large", "message": "request body too large"}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if not path.startswith("/api/docs") and not path.startswith("/api/redoc"):
        response.headers["Content-Security-Policy"] = CSP
    return response


# ---------------------------------------------------------------- error handling (no stack traces to users)
@app.exception_handler(HTTPException)
async def http_exc(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"error": "http_error", "message": str(exc.detail)}
    return JSONResponse(detail, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_exc(_: Request, exc: RequestValidationError):
    errors = [{"loc": [str(x) for x in e.get("loc", [])], "msg": e.get("msg", "")} for e in exc.errors()]
    return JSONResponse({"error": "validation_error", "message": "request validation failed", "details": errors},
                        status_code=422)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("unhandled error: %s", exc)
    return JSONResponse({"error": "internal_error", "message": "an unexpected error occurred"}, status_code=500)


app.include_router(router)

# ---------------------------------------------------------------- serve built frontend (single-service deploy)
dist = Path(settings.frontend_dist)
if dist.exists() and (dist / "index.html").exists():
    if (dist / "assets").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"error": "not_found", "message": "unknown API route"}, status_code=404)
        candidate = (dist / full_path).resolve()
        if full_path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")
