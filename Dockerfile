# Single-service image: builds the React dashboard, then serves it and the API from FastAPI.
# Build:  docker build -t simcity-ai .
# Run:    docker run -p 8000:8000 simcity-ai   ->  http://localhost:8000

# ---------- stage 1: frontend build
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ARG VITE_MAPBOX_TOKEN=""
ENV VITE_MAPBOX_TOKEN=${VITE_MAPBOX_TOKEN}
RUN npm run build

# ---------- stage 2: API runtime
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SIMCITY_ENV=production \
    SIMCITY_DATA_DIR=/app/data/processed \
    SIMCITY_DB_PATH=/app/var/simcity.db \
    SIMCITY_EXPORT_DIR=/app/var/exports \
    SIMCITY_FRONTEND_DIST=/app/frontend/dist \
    PORT=8000
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY backend/ backend/
COPY data/processed/ data/processed/
COPY --from=frontend /app/frontend/dist frontend/dist
# run as an unprivileged user; only /app/var is writable
RUN useradd --create-home --uid 10001 simcity && mkdir -p /app/var/exports && chown -R simcity /app/var
USER simcity
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/health',timeout=4)"
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --workers 1"]
