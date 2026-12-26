"""Monotonic per-turn budget shared by planner passes and read batches."""

from dataclasses import dataclass
from time import monotonic


@dataclass(frozen=True)
class TurnBudget:
    deadline: float
    reserve: float

    @classmethod
    def start(cls, seconds: float, reserve: float):
        if not 0 <= reserve < seconds:
            raise ValueError("invalid delivery reserve")
        return cls(monotonic() + seconds, reserve)

    def remaining(self, *, delivery: bool = False) -> float:
        return max(0.0, self.deadline - monotonic() - (0 if delivery else self.reserve))
