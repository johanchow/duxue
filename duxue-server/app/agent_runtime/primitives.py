"""Shared execution primitives for Agent loops, Tools, and Gates.

This module belongs to the platform runtime kernel and must never import any
business domain (`app.contexts.*`) or capability package.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

ToolStatus = Literal["ok", "denied", "invalid_input", "tool_error"]
ToolErrorCode = Literal[
    "tool_not_permitted",
    "role_not_permitted",
    "skill_not_permitted",
    "invalid_tool_input",
    "handler_missing",
    "tool_timeout",
    "tool_capacity_exhausted",
    "tool_unavailable",
    "access_denied",
    "execution_failed",
    "invalid_tool_output",
]
TOOL_ERROR_CODES: frozenset[str] = frozenset(
    {
        "tool_not_permitted",
        "role_not_permitted",
        "skill_not_permitted",
        "invalid_tool_input",
        "handler_missing",
        "tool_timeout",
        "tool_capacity_exhausted",
        "tool_unavailable",
        "access_denied",
        "execution_failed",
        "invalid_tool_output",
    }
)


@dataclass(frozen=True)
class ToolResult:
    tool_id: str
    status: ToolStatus
    data: dict[str, Any] = field(default_factory=dict)
    error_code: ToolErrorCode | str | None = None


class ToolExecutionError(RuntimeError):
    """Structured tool failure translated by ToolExecutor into a closed ToolErrorCode."""

    def __init__(
        self,
        error_code: ToolErrorCode,
        *,
        reason: str = "",
        message: str = "",
    ) -> None:
        if error_code not in TOOL_ERROR_CODES:
            raise ValueError(f"unknown tool error code: {error_code}")
        super().__init__(message or reason or error_code)
        self.error_code: ToolErrorCode = error_code
        self.reason = reason
        self.message = message


GateSafetyClass = Literal["protected", "standard"]
GateOnError = Literal["deny", "abort", "drop_optional_output", "deliver_with_warning"]
GateOnDeny = Literal["deny", "abort", "drop_optional_output", "deliver_with_warning"]

GATE_SAFETY_CLASSES: frozenset[str] = frozenset({"protected", "standard"})
GATE_ON_ERROR_VALUES: frozenset[str] = frozenset(
    {"deny", "abort", "drop_optional_output", "deliver_with_warning"}
)
_PROTECTED_DISALLOWED_POLICIES: frozenset[str] = frozenset(
    {"deliver_with_warning", "drop_optional_output"}
)


class GateVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["allow", "deny", "unknown"]
    reason_code: str


@dataclass(frozen=True)
class GatePolicy:
    """Enforcement policy attached to a Gate."""

    safety_class: GateSafetyClass = "protected"
    on_deny: GateOnDeny = "deny"
    on_error: GateOnError = "deny"

    def __post_init__(self) -> None:
        if self.safety_class == "protected":
            if self.on_deny in _PROTECTED_DISALLOWED_POLICIES:
                raise ValueError(
                    f"protected Gate cannot relax on_deny to {self.on_deny}"
                )
            if self.on_error in _PROTECTED_DISALLOWED_POLICIES:
                raise ValueError(
                    f"protected Gate cannot relax on_error to {self.on_error}"
                )


@dataclass(frozen=True)
class GateOutcome:
    """Structured outcome of evaluating a single Gate."""

    gate_id: str
    verdict: Literal["allow", "deny", "unknown"]
    reason_code: str
    policy: GatePolicy = field(default_factory=GatePolicy)
    message: str = ""

    @property
    def blocks(self) -> bool:
        if self.verdict == "allow":
            return False
        if self.verdict == "deny":
            return self.policy.safety_class == "protected" or self.policy.on_deny in {
                "deny",
                "abort",
            }
        return self.policy.safety_class == "protected" or self.policy.on_error in {
            "deny",
            "abort",
        }

    @property
    def is_warning(self) -> bool:
        return self.verdict != "allow" and not self.blocks

    def to_warning_dict(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "verdict": self.verdict,
            "reason_code": self.reason_code,
            "message": self.message,
        }


@dataclass(frozen=True)
class GateEvaluation:
    """Aggregated result of evaluating all required Gates for a phase."""

    outcomes: tuple[GateOutcome, ...] = ()

    @property
    def blocking(self) -> tuple[GateOutcome, ...]:
        return tuple(o for o in self.outcomes if o.blocks)

    @property
    def warnings(self) -> tuple[GateOutcome, ...]:
        return tuple(o for o in self.outcomes if o.is_warning)

    @property
    def allowed(self) -> bool:
        return not self.blocking
