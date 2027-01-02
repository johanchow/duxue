"""Optional diagnostics for the image-evidence gate. Never an approval token."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator


class WrittenSum(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: int = Field(ge=1, le=100)
    expression: str = Field(min_length=1, max_length=120)
    submitted: str = Field(min_length=1, max_length=120)


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: int = Field(ge=1, le=100)
    bbox: list[float] = Field(min_length=4, max_length=4)
    check: Literal["unit", "sign", "carry", "order", "steps", "evidence", "scope"] | None = None


class ArithmeticPage(BaseModel):
    positions: list[Position] = Field(default_factory=list, max_length=100)
    model_config = ConfigDict(extra="forbid")
    numbering: Literal["printed", "reading_order"] = "printed"
    total: int = Field(ge=1, le=100)
    written: list[WrittenSum] = Field(min_length=1, max_length=40)
    unreadable: list[int] = Field(default_factory=list, max_length=100)


class WrittenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    number: int = Field(ge=1, le=100)
    task: str = Field(min_length=1, max_length=300)
    submitted: str = Field(min_length=1, max_length=300)
    verdict: Literal["correct", "incorrect", "partial", "uncertain"]
    basis: str = Field(min_length=1, max_length=300)


class MixedPage(ArithmeticPage):
    written: list[WrittenSum] = Field(default_factory=list, max_length=40)
    responses: list[WrittenResponse] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _require_any_submission(self):
        if not self.written and not self.responses:
            raise ValueError("written 和 responses 至少填写一项已作答内容")
        return self


class RowApproval(BaseModel):
    """Only named rows are approved for server-rendered verdicts."""

    model_config = ConfigDict(extra="forbid", strict=True)
    image_matches: bool
    approved_rows: list[int] = Field(max_length=100)


class EvidenceIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    row: int = Field(ge=0)
    reason: Literal[
        "unreadable", "not_visible", "transcription", "verdict", "coverage", "other"
    ]


ISSUES = TypeAdapter(list[EvidenceIssue])
ISSUE_SCHEMA = {
    "type": "array",
    "maxItems": 32,
    "items": EvidenceIssue.model_json_schema(),
}


def strip_extension(document: dict) -> None:
    if document.get("id") != "tutoring.leak-judge":
        return
    schema = document.get("provider_output_schema", {})
    properties = schema.get("properties", {})
    if "evidence_issues" not in properties:
        return
    if properties.pop("evidence_issues") != ISSUE_SCHEMA:
        raise ValueError("invalid worksheet evidence diagnostics contract")
    if "evidence_issues" in schema.get("required", []):
        schema["required"].remove("evidence_issues")
