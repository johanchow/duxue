"""Record the decision taken by the caller, without recording student data."""

from contextlib import contextmanager

from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.observability.telemetry import edu_agent_span


@contextmanager
def delivery_check(name: str):
    with edu_agent_span("check", name) as span:
        decision = {"verdict": "unknown", "reason_code": "invalid_result"}
        try:
            yield decision
        except Exception as exc:
            timeout = isinstance(exc, TimeoutError) or (
                isinstance(exc, ModelGatewayError) and exc.outcome == "timeout"
            )
            decision.update(
                verdict="unknown", reason_code="timeout" if timeout else "judge_error"
            )
            raise
        finally:
            for key, value in decision.items():
                span.set_attribute(f"agent.gate.{key}", value)
                span.set_attribute(f"langfuse.observation.metadata.{key}", value)
