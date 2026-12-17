"""A single untrusted parameter reading, scoped to one chat turn."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class StageObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    thread_id: UUID
    artifact_id: UUID
    version: StrictInt = Field(ge=1, le=2147483647)
    parameters: dict[str, StrictInt | float] = Field(min_length=1, max_length=16)

    # Reject strings and bools before any numeric coercion.

    @field_validator("parameters", mode="before")
    @classmethod
    def numeric(cls, values):
        if not isinstance(values, dict) or any(
            not isinstance(k, str) or len(k) > 40 or type(v) not in (int, float)
            for k, v in values.items()
        ):
            raise ValueError("invalid stage parameters")
        return values
