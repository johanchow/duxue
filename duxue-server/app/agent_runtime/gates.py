"""Run side-effect-free domain checks before writes and final delivery."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextvars import copy_context
from threading import BoundedSemaphore
from typing import Any

from app.agent_runtime.gate_definition import GateSpec, record_gate
from app.agent_runtime.primitives import (
    GateEvaluation,
    GateOutcome,
    GatePolicy,
    GateVerdict,
)
from app.infrastructure.observability.telemetry import edu_agent_span

_workers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="edu-gate")
_slots = BoundedSemaphore(8)

GateHandler = Callable[[str, Any], bool | GateVerdict | GateOutcome]


class GateRunner:
    def __init__(
        self,
        handlers: dict[str, GateHandler] | None = None,
        *,
        definitions: dict[str, GateSpec] | None = None,
        policies: dict[str, GatePolicy] | None = None,
        timeout_seconds: float = 2.0,
        timeouts: dict[str, float] | None = None,
    ) -> None:
        self.handlers = dict(handlers or {})
        self.definitions = dict(definitions or {})
        self.policies = dict(policies or {})
        for key, spec in self.definitions.items():
            if (
                key != spec.id
                or self.policies.setdefault(key, spec.policy) != spec.policy
            ):
                raise ValueError(f"conflicting gate definition: {key}")
        self.timeout_seconds = timeout_seconds
        self.timeouts = dict(timeouts or {})

    def policy_for(self, gate_id: str) -> GatePolicy:
        return self.policies.get(gate_id, GatePolicy())

    def evaluate(
        self,
        required: Iterable[str],
        *,
        phase: str,
        candidate: Any,
    ) -> GateEvaluation:
        outcomes: list[GateOutcome] = []
        for gate in sorted(required):
            policy = self.policy_for(gate)
            with edu_agent_span(
                "policy",
                gate,
                **{"agent.phase": phase, "langfuse.observation.metadata.phase": phase},
            ) as span:
                outcome = self._check(
                    gate, self.handlers.get(gate), policy, phase, candidate
                )
                record_gate(span, self.definitions.get(gate), outcome)
                outcomes.append(outcome)
                if outcome.blocks:
                    break
        return GateEvaluation(outcomes=tuple(outcomes))

    def allows(self, required: Iterable[str], *, phase: str, candidate: Any) -> bool:
        return self.evaluate(required, phase=phase, candidate=candidate).allowed

    def _check(
        self,
        gate_id: str,
        handler: GateHandler | None,
        policy: GatePolicy,
        phase: str,
        candidate: Any,
    ) -> GateOutcome:
        if handler is None:
            return GateOutcome(
                gate_id=gate_id,
                verdict="unknown",
                reason_code="gate_handler_missing",
                policy=policy,
            )
        if not _slots.acquire(blocking=False):
            return GateOutcome(
                gate_id=gate_id,
                verdict="unknown",
                reason_code="gate_capacity_exhausted",
                policy=policy,
            )
        try:
            work = _workers.submit(copy_context().run, handler, phase, candidate)
        except RuntimeError:
            _slots.release()
            return GateOutcome(
                gate_id=gate_id,
                verdict="unknown",
                reason_code="gate_executor_unavailable",
                policy=policy,
            )
        work.add_done_callback(lambda _: _slots.release())
        timeout = self.timeouts.get(gate_id, self.timeout_seconds)
        try:
            raw = work.result(timeout=timeout)
        except TimeoutError:
            work.cancel()
            return GateOutcome(
                gate_id=gate_id,
                verdict="unknown",
                reason_code="gate_timeout",
                policy=policy,
            )
        except Exception:  # noqa: BLE001 - gate errors must normalize to unknown
            return GateOutcome(
                gate_id=gate_id,
                verdict="unknown",
                reason_code="gate_exception",
                policy=policy,
            )
        return self._normalize_result(gate_id, raw, policy)

    @staticmethod
    def _normalize_result(gate_id: str, raw: Any, policy: GatePolicy) -> GateOutcome:
        if (
            isinstance(raw, GateOutcome)
            and raw.gate_id == gate_id
            and raw.verdict in ("allow", "deny", "unknown")
            and isinstance(raw.reason_code, str)
        ):
            return GateOutcome(
                gate_id, raw.verdict, raw.reason_code, policy, raw.message
            )
        if isinstance(raw, GateVerdict):
            return GateOutcome(
                gate_id=gate_id,
                verdict=raw.verdict,
                reason_code=raw.reason_code,
                policy=policy,
            )
        if raw is True:
            return GateOutcome(
                gate_id=gate_id,
                verdict="allow",
                reason_code="ok",
                policy=policy,
            )
        if raw is False:
            return GateOutcome(
                gate_id=gate_id,
                verdict="deny",
                reason_code="gate_denied",
                policy=policy,
            )
        return GateOutcome(
            gate_id=gate_id,
            verdict="unknown",
            reason_code="invalid_gate_result",
            policy=policy,
        )
