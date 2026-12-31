"""Wall-clock schedules and the immutable scope of an adult delegation."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Schedule(Contract):
    frequency: Literal["once", "daily", "weekly"]
    timezone: str = "Asia/Shanghai"
    at: time
    on: date | None = None
    weekdays: list[Annotated[int, Field(ge=1, le=7)]] = Field(
        default_factory=list, max_length=7
    )

    @model_validator(mode="after")
    def validate_clock(self):
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("未知时区") from exc
        if self.at.tzinfo or self.at.second or self.at.microsecond:
            raise ValueError("请指定本地小时和分钟")
        if (self.frequency == "once") != (self.on is not None):
            raise ValueError("单次任务需要日期")
        if (self.frequency == "weekly") != bool(self.weekdays):
            raise ValueError("每周任务需要选择星期")
        return self

    def next_after(self, instant: datetime) -> datetime | None:
        zone = ZoneInfo(self.timezone)
        today = instant.astimezone(zone).date()
        # Choose the first occurrence in a fold. Skip nonexistent local times.
        for offset in range(1 if self.on else 15):
            day = self.on or today + timedelta(days=offset)
            if self.weekdays and day.isoweekday() not in self.weekdays:
                continue
            local = datetime.combine(day, self.at, zone)
            candidate = local.astimezone(UTC)
            if candidate > instant and candidate.astimezone(zone) == local:
                return candidate
        return None


class Requirement(Contract):
    goal: str = Field(min_length=1, max_length=600)
    capabilities: list[str] = Field(max_length=12)
    limitation: str | None = Field(default=None, min_length=1, max_length=500)


class Plan(Contract):
    instruction: str = Field(min_length=1, max_length=1800)
    schedule: Schedule | None = None
    ward_id: UUID | None = None
    thread_id: UUID | None = None
    requirements: list[Requirement] = Field(min_length=1, max_length=16)

    def accepted(self, available: set[str]) -> list[Requirement]:
        return [
            item
            for item in self.requirements
            if not item.limitation and set(item.capabilities) <= available
        ]

    def executable_text(self, available: set[str]) -> str:
        goals = self.accepted(available)
        if len(goals) == len(self.requirements):
            return self.instruction
        return "\n".join(item.goal for item in goals)


class Proposal(Contract):
    schedule: Schedule | None
    requirements: list[Requirement] = Field(min_length=1, max_length=16)
    clarification: str | None


class Review(Contract):
    missing: list[str] = Field(max_length=16)
    complete: bool
