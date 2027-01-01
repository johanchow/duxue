"""Observe explicit business calls without changing their signature or fallback."""

from collections.abc import Callable
from contextlib import contextmanager
from functools import wraps
from typing import Literal, ParamSpec, TypeVar

from app.agent_runtime.gate_definition import GateSpec, record_gate
from app.agent_runtime.primitives import GateVerdict
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.observability.telemetry import edu_agent_span

P = ParamSpec("P")
V = TypeVar("V", bound=GateVerdict)


class WorksheetVerdict(GateVerdict):
    text: str | None = None
    marks: tuple[dict, ...] = ()
    receipt: tuple[int | None, int, int] | None = None

    @property
    def coverage(self) -> Literal["full", "partial"] | None:
        if self.receipt is None:
            return None
        total, correct, incorrect = self.receipt
        return "full" if correct + incorrect == total else "partial"


def gate_error(exc: Exception, *, fallback: str = "judge_error") -> GateVerdict:
    timeout = isinstance(exc, TimeoutError) or (
        isinstance(exc, ModelGatewayError) and exc.outcome == "timeout"
    )
    return GateVerdict(
        verdict="unknown", reason_code="timeout" if timeout else fallback
    )


def gate(spec: GateSpec):
    """Declare a typed check. Importing a module never registers a global handler."""

    def decorate(check: Callable[P, V]) -> Callable[P, V]:
        @wraps(check)
        def run(*args: P.args, **kwargs: P.kwargs) -> V:
            with edu_agent_span("check", spec.id) as span:
                try:
                    result = check(*args, **kwargs)
                    if not isinstance(result, GateVerdict):
                        raise TypeError("gate must return GateVerdict")
                except Exception as exc:
                    record_gate(span, spec, gate_error(exc))
                    raise
                record_gate(span, spec, result)
                if isinstance(result, WorksheetVerdict) and result.receipt:
                    _, correct, incorrect = result.receipt
                    for key, value in (
                        ("coverage", result.coverage),
                        ("checked", correct + incorrect),
                    ):
                        span.set_attribute(f"agent.gate.{key}", value)
                        span.set_attribute(
                            f"langfuse.observation.metadata.{key}", value
                        )
                return result

        run.gate_spec = spec
        return run

    return decorate


@contextmanager
def observe_exit(span):
    """Reuse the tutoring step span, including early exits and unavailable checks."""
    from app.application.gates.catalog import TUTOR_EXIT

    decision = GateVerdict(verdict="unknown", reason_code="gate_exception")

    def finish(failure: str | None):
        nonlocal decision
        verdict = "deny" if failure else "allow"
        if failure in {"math_check_failed", "leak_check_failed"}:
            verdict = "unknown"
        decision = GateVerdict(verdict=verdict, reason_code=failure or "approved")
        span.set_attribute("agent.check.result", "rejected" if failure else "pass")

    try:
        yield finish
    except Exception as exc:
        decision = gate_error(exc, fallback="gate_exception")
        raise
    finally:
        record_gate(span, TUTOR_EXIT, decision)
