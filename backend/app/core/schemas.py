"""Pydantic request / response schemas."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import settings
from app.sim.policies import POLICY_TYPES

PolicyType = Literal[
    "industrial_to_residential", "industrial_to_mixed_use", "commercial_development", "high_density_residential",
    "affordable_housing", "transit_corridor", "transit_station", "development_restriction",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SimulationParams(Strict):
    n_households: int = Field(1000, ge=settings.min_agents, le=settings.max_agents,
                              description="Number of household agents (workers, businesses and landlords are derived)")
    years: int = Field(5, ge=1, le=settings.max_years)
    seed: int = Field(42, ge=0, le=2**31 - 1)
    population_growth: float = Field(0.004, ge=-0.05, le=0.05)
    economic_growth: float = Field(0.02, ge=-0.10, le=0.10)
    wage_inflation: float = Field(0.025, ge=-0.05, le=0.15)
    rent_inflation: float = Field(0.03, ge=-0.05, le=0.15)
    rental_price_elasticity: float = Field(0.6, ge=0.0, le=3.0)
    housing_development_rate: float = Field(0.012, ge=0.0, le=0.10)
    construction_cost_per_unit: float = Field(380000, ge=100000, le=2000000)
    affordable_share: float = Field(0.2, ge=0.0, le=1.0)
    relocation_sensitivity: float = Field(1.0, ge=0.1, le=3.0)
    transportation_investment: float = Field(0.0, ge=0.0, le=1.0)
    rezoning_buildout_rate: float = Field(0.15, ge=0.0, le=0.5)


class PolicyIn(Strict):
    name: str = Field(..., min_length=1, max_length=120, pattern=r"^[\w\s\-–.,()/&'#:+]+$")
    type: PolicyType
    geometry: dict[str, Any] | None = None
    zone_ids: list[str] | None = Field(None, max_length=262)
    params: dict[str, float] = Field(default_factory=dict)

    @field_validator("zone_ids")
    @classmethod
    def _zone_ids(cls, v):
        if v is not None:
            for z in v:
                if not (2 <= len(z) <= 8 and z.isalnum()):
                    raise ValueError("zone ids must be short alphanumeric codes (e.g. QN0201)")
        return v


class PolicyOut(BaseModel):
    id: str
    name: str
    type: str
    geometry: dict[str, Any] | None
    zone_ids: list[str] | None
    params: dict[str, float]
    created_at: str
    affected_zones: list[str] = []


class RunRequest(Strict):
    params: SimulationParams = Field(default_factory=SimulationParams)
    policy_ids: list[str] = Field(default_factory=list, max_length=settings.max_policies_per_run)
    label: str = Field("Simulation run", max_length=120)
    scenario_id: str | None = Field(None, max_length=32)


class JobRef(Strict):
    job_id: str = Field(..., min_length=4, max_length=32, pattern=r"^[a-f0-9]+$")


class JobStatus(BaseModel):
    job_id: str
    label: str
    status: Literal["queued", "running", "paused", "completed", "failed", "cancelled"]
    progress: float
    year: int
    years: int
    stage: str
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    scenario_id: str | None = None
    n_households: int


class ScenarioIn(Strict):
    name: str = Field(..., min_length=1, max_length=120, pattern=r"^[\w\s\-–.,()/&'#:+]+$")
    description: str = Field("", max_length=1000)
    params: SimulationParams = Field(default_factory=SimulationParams)
    policy_ids: list[str] = Field(default_factory=list, max_length=settings.max_policies_per_run)
    run: bool = True


class GentrificationWeightsIn(Strict):
    rent_growth: float = Field(0.25, ge=0, le=1)
    value_growth: float = Field(0.10, ge=0, le=1)
    income_change: float = Field(0.15, ge=0, le=1)
    affordability_loss: float = Field(0.20, ge=0, le=1)
    displacement: float = Field(0.20, ge=0, le=1)
    composition_change: float = Field(0.10, ge=0, le=1)


def policy_type_catalogue() -> dict:
    from app.sim.policies import PARAM_SPECS
    return {k: {"label": v, "params": {p: {"default": d, "min": lo, "max": hi} for p, (d, lo, hi) in PARAM_SPECS[k].items()}}
            for k, v in POLICY_TYPES.items()}
