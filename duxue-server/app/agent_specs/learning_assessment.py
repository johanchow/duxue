"""Optional, tool-free post-turn assessment wire contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.contexts.tutoring.domain.learning_progress import Independence, Progress

ASSESSOR = "tutoring.learning-assessor"


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Progress
    independence: Independence
    demonstrated: str = Field(max_length=180)
    remaining_gap: str = Field(max_length=180)
    evidence: str = Field(max_length=180)
    guidance: Literal["targeted", "generic", "misleading", "unknown"]
