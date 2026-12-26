"""Static gate identity and safe trace fields. No handler registration or scheduling."""

from dataclasses import dataclass, field
from typing import Literal

from app.agent_runtime.primitives import GateOutcome, GatePolicy, GateVerdict


@dataclass(frozen=True)
class GateSpec:
    id: str
    title: str
    purpose: str
    kind: Literal["code", "judge"]
    component: str | None = None
    policy: GatePolicy = field(default_factory=GatePolicy)

    def __post_init__(self):
        if not all(s.strip() for s in (self.id, self.title, self.purpose)):
            raise ValueError("gate identity, title and purpose are required")
        if (self.kind == "judge") != bool(self.component):
            raise ValueError("only judge gates require a model component")


def record_gate(span, spec: GateSpec | None, result: GateOutcome | GateVerdict):
    """Whitelist decision fields. Subclasses may contain private delivery data."""
    if isinstance(result, GateOutcome):
        policy, gate_id, allowed = result.policy, result.gate_id, not result.blocks
    else:
        assert spec is not None
        policy, gate_id, allowed = spec.policy, spec.id, result.verdict == "allow"
    fields = {
        "gate_id": gate_id,
        "verdict": result.verdict,
        "reason_code": result.reason_code,
        "allowed": allowed,
        "safety_class": policy.safety_class,
        "on_error": policy.on_error,
        "on_deny": policy.on_deny,
    }
    if spec:
        fields.update(title=spec.title, gate_kind=spec.kind)
        if spec.component:
            fields["component"] = spec.component
    for key, value in fields.items():
        span.set_attribute(f"agent.gate.{key.removeprefix('gate_')}", value)
        span.set_attribute(f"langfuse.observation.metadata.{key}", value)
