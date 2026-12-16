"""A scoped observation about a response to guidance, never a mastery claim."""

from dataclasses import dataclass
from typing import Literal

Progress = Literal[
    "unknown", "misconception", "stalled", "partial", "progressed", "demonstrated"
]
Independence = Literal["unknown", "repeated", "with_hint", "independent"]


@dataclass(frozen=True)
class UnderstandingState:
    demonstrated: str
    remaining_gap: str


@dataclass(frozen=True)
class LearningProgress:
    status: Progress
    independence: Independence
    understanding: UnderstandingState

    def __post_init__(self):
        if self.status == "demonstrated" and self.independence != "independent":
            raise ValueError("independent evidence required")
        if self.status in {"progressed", "partial", "demonstrated"} and (
            not self.understanding.demonstrated.strip()
            or self.independence in {"unknown", "repeated"}
        ):
            raise ValueError("student contribution required")
