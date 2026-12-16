"""Optional diagnostics for the image-evidence gate. Never an approval token."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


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
