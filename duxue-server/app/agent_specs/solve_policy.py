"""Per-snapshot solve strategy. Scheduling and consensus constraints belong to code."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FILE = "policies/solve-tiers.json"


class Tier(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    foreground: Literal["off", "low", "medium"]
    foreground_seconds: int = Field(ge=2, le=55)


class VerifiedTier(Tier):
    reasoning: Literal["model", "off", "low", "medium", "high"]
    route_seconds: int = Field(ge=2, le=180)


class StandardTier(VerifiedTier):
    allow_backup: bool


class SolvePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    T0: Tier
    T1: StandardTier
    T2: VerifiedTier


def current_policy():
    from app.agent_specs.definitions import load_definitions

    return getattr(load_definitions(), "solve_policy", None)


def expand(files):
    from app.agent_specs.operation_bindings import documents

    bindings = documents()
    if bindings.keys() & files.keys():
        raise ValueError("operation bindings are code-owned")
    return {**bindings, **{k: v for k, v in files.items() if k != FILE}}
