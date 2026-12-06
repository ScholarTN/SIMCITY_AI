"""Application settings loaded from environment variables (see .env.example)."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIMCITY_", env_file=".env", extra="ignore")

    env: str = "development"
    data_dir: str = str(ROOT / "data" / "processed")
    db_path: str = str(ROOT / "data" / "simcity.db")
    export_dir: str = str(ROOT / "data" / "exports")
    frontend_dist: str = str(ROOT / "frontend" / "dist")
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    max_agents: int = 10000
    min_agents: int = 200
    max_years: int = 10
    max_concurrent_jobs: int = 2
    max_queued_jobs: int = 4
    rate_limit_per_minute: int = 120
    sim_rate_limit_per_minute: int = 10
    max_policies_per_run: int = 20
    max_polygon_vertices: int = 500

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
