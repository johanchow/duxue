"""Untrusted inputs and displayed results, scoped to one chat turn."""

from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)


class StageObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    thread_id: UUID
    artifact_id: UUID
    version: StrictInt = Field(ge=1, le=2147483647)
    parameters: dict[str, StrictInt | float] = Field(
        default_factory=dict, max_length=16
    )
    observations: dict[str, StrictInt | float | None] = Field(
        default_factory=dict, max_length=16
    )

    view: Literal["walkthrough"] | None = None
    subquestion_id: str | None = Field(None, pattern=r"^[\w.:-]{1,64}$")
    current_step: StrictInt | None = Field(None, ge=0, le=63)
    progress: float | None = Field(None, strict=True, ge=0, le=1)

    @model_validator(mode="after")
    def position(self):
        fields = (self.view, self.subquestion_id, self.current_step)
        if any(v is None for v in fields) and any(
            v is not None for v in (*fields, self.progress)
        ):
            raise ValueError("incomplete walkthrough position")
        return self

    # Reject strings and bools before any numeric coercion.

    @field_validator("parameters", "observations", mode="before")
    @classmethod
    def numeric(cls, values, info):
        if not isinstance(values, dict) or any(
            not isinstance(k, str)
            or len(k) > 40
            or (
                not (v is None and info.field_name == "observations")
                and (type(v) not in (int, float) or abs(v) > 1e12)
            )
            for k, v in values.items()
        ):
            raise ValueError("invalid stage readings")
        return values
