from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PronunciationNote(BaseModel):
    model_config = ConfigDict(extra="ignore")
    segment: str | None = None
    kind: Literal["stress", "linking", "weak_form", "reduction", "intonation"]
    explanation: str = Field(min_length=1, max_length=240)


class LessonBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source_text: str = Field(min_length=1, max_length=300)
    locale: Literal["en-US", "en-GB"]
    introduction: str = Field(min_length=1, max_length=240)
    reading_guide: str = Field(min_length=1, max_length=480)
    notes: list[PronunciationNote] = Field(default_factory=list, max_length=5)


class PronunciationCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=1200)
    lessons: list[LessonBody] = Field(min_length=1, max_length=8)
