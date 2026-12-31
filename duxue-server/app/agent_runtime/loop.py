"""EduAgentOrchestrator: Application-layer Process Manager for dual-role Education General Agent.

Supports Default General Mode (safe read-only base tools only) and progressive
Skill disclosure via `agent.load_skill`, emitting nested OTel/Langfuse spans.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Literal
from uuid import uuid4

from app.agent_runtime.budget import TurnBudget
from app.agent_runtime.gates import GateRunner
from app.agent_runtime.read_batch import ReadCall
from app.agent_runtime.registry import (
    SkillRegistry,
    SkillSpec,
    ToolContext,
    ToolExecutor,
    ToolRegistry,
    ToolResult,
)
from app.application.agent_entry.role_policy import (
    RolePolicyDecision,
    evaluate_role_policy,
)
from app.infrastructure.ai.client import model_time_budget
from app.infrastructure.ai.errors import ModelTimeBudgetExceeded
from app.infrastructure.observability.telemetry import (
    bind_agent_context,
    edu_agent_span,
    set_observation_payload,
)


@dataclass
class AgentRunRecord:
    run_id: str
    owner_id: str
    owner_role: str
    thread_id: str | None
    status: Literal["running", "completed", "cancelled", "failed"] = "running"
    active_skill_id: str | None = None
    loaded_skills: list[str] = field(default_factory=list)
    planned_steps: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class AgentRunStore:
    """Thread-safe ephemeral run store for progress projection and cancellation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, AgentRunRecord] = {}

    def create(self, *, owner_id: str, owner_role: str, thread_id: str | None) -> AgentRunRecord:
        record = AgentRunRecord(
            run_id=str(uuid4()),
            owner_id=owner_id,
            owner_role=owner_role,
            thread_id=thread_id,
        )
        with self._lock:
            self._runs[record.run_id] = record
        return record

    def get(self, run_id: str) -> AgentRunRecord | None:
        with self._lock:
            return self._runs.get(run_id)

    def push_event(self, run_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is not None:
                rec.events.append(event)
                rec.updated_at = datetime.now(timezone.utc)

    def finish(self, run_id: str, *, result: dict | None = None, failure: str | None = None) -> bool:
        """Publish a terminal result only if cancellation hasn't won the lock."""
        with self._lock:
            rec = self._runs[run_id]
            if rec.status != "running":
                return False
            rec.status = "failed" if failure else "completed"
            rec.result = result
            rec.updated_at = datetime.now(timezone.utc)
            rec.events.append({"event": "failed", "reason": failure} if failure else
                              {"event": "completed", "run_id": run_id, "result": result})
            return True

    def cancel(self, run_id: str, *, owner_id: str) -> AgentRunRecord | None:
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is None or rec.owner_id != owner_id:
                return None
            if rec.status == "running":
                rec.status = "cancelled"
                rec.events.append({"event": "cancelled", "run_id": run_id})
                rec.updated_at = datetime.now(timezone.utc)
            return rec


@dataclass(frozen=True)
class OrchestratorStep:
    """Single step proposed by the planner/model callback."""

    action: Literal["load_skill", "call_tool", "respond"]
    skill_id: str | None = None
    tool_id: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    content: str = ""
    interaction_kind: str = "text"
    artifact_id: str | None = None
    artifacts: tuple[dict[str, Any], ...] = ()
    calls: tuple[ReadCall, ...] = ()

    def __post_init__(self):
        if self.calls and (self.action != "call_tool" or self.tool_id is not None or self.tool_args):
            raise ValueError("native reads cannot be combined with another action")
        if self.action == "call_tool" and not (self.calls or self.tool_id):
            raise ValueError("missing tool call")


PlannerFn = Callable[
    [dict[str, Any]],
    OrchestratorStep,
]


@dataclass(frozen=True)
class AgentRunOutcome:
    run_id: str
    status: Literal["completed", "cancelled", "failed"]
    content: str
    interaction_kind: str
    active_skill_id: str | None
    registered_gates: frozenset[str]
    tool_results: tuple[ToolResult, ...]
    artifact_id: str | None = None
    loaded_skills: tuple[str, ...] = ()
    artifacts: tuple[dict[str, Any], ...] = ()
    warnings: tuple[dict[str, Any], ...] = ()
    degraded: bool = False


class EduAgentOrchestrator:
    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        skill_registry: SkillRegistry,
        run_store: AgentRunStore | None = None,
        max_steps: int = 8,
        max_gate_repairs: int = 2,
        gates: GateRunner | None = None,
    ) -> None:
        self.tool_registry = tool_registry
        self.skill_registry = skill_registry
        self.executor = ToolExecutor(tool_registry)
        self.run_store = run_store or AgentRunStore()
        self.gates = gates or GateRunner()
        self.max_steps = max_steps
        self.max_gate_repairs = max_gate_repairs

    def run(
        self,
        *,
        ctx: ToolContext,
        message: str,
        planner: PlannerFn,
        attachments: list[str] | None = None,
        budget: TurnBudget | None = None,
    ) -> AgentRunOutcome:
        policy: RolePolicyDecision = evaluate_role_policy(
            role=ctx.actor_role,
            context_ward_bound=bool(ctx.context_ward_id),
        )
        record = self.run_store.create(
            owner_id=ctx.actor_id,
            owner_role=policy.role,
            thread_id=ctx.thread_id,
        )
        active_tools: set[str] = set(policy.base_tools)
        registered_gates: set[str] = set(policy.mandatory_gates)
        active_skill: SkillSpec | None = None
        loaded_skills: list[str] = []
        tool_results: list[ToolResult] = []
        warnings: list[dict[str, Any]] = []
        gate_feedback: list[dict[str, Any]] = []
        gate_repairs = 0
        visible_skills = self.skill_registry.visible_catalog(policy)

        def _planner_state(step_index: int, *, force_respond: bool = False) -> dict[str, Any]:
            return {
                "step_index": step_index,
                "message": message,
                "attachments": attachments or [],
                "role": policy.role,
                "visible_skills": visible_skills,
                "active_skill": active_skill.model_dump() if active_skill else None,
                "loaded_skills": list(loaded_skills),
                "active_tools": sorted(active_tools),
                "tool_results": [
                    {
                        "tool_id": r.tool_id,
                        "status": r.status,
                        "data": r.data,
                        "error_code": r.error_code,
                    }
                    for r in tool_results
                ],
                "warnings": list(warnings),
                "gate_feedback": list(gate_feedback),
                "force_respond": force_respond,
            }

        def _cancelled() -> AgentRunOutcome:
            return AgentRunOutcome(
                run_id=record.run_id, status="cancelled", content="", interaction_kind="text",
                active_skill_id=active_skill.id if active_skill else None,
                registered_gates=frozenset(registered_gates), tool_results=tuple(tool_results),
                loaded_skills=tuple(loaded_skills),
            )

        def _complete(step: OrchestratorStep, *, degraded: bool = False) -> AgentRunOutcome:
            outcome = AgentRunOutcome(
                run_id=record.run_id,
                status="completed",
                content=step.content,
                interaction_kind=step.interaction_kind,
                active_skill_id=active_skill.id if active_skill else None,
                registered_gates=frozenset(registered_gates),
                tool_results=tuple(tool_results),
                artifact_id=step.artifact_id,
                loaded_skills=tuple(loaded_skills),
                artifacts=step.artifacts,
                warnings=tuple(warnings),
                degraded=degraded or bool(warnings),
            )
            result = {
                "content": outcome.content,
                "interaction_kind": outcome.interaction_kind,
                "active_skill_id": outcome.active_skill_id,
                "loaded_skills": list(outcome.loaded_skills),
                "artifact_id": outcome.artifact_id,
                "artifacts": list(outcome.artifacts),
                "warnings": list(outcome.warnings),
                "degraded": outcome.degraded,
            }
            if not self.run_store.finish(record.run_id, result=result):
                return _cancelled()
            set_observation_payload(
                turn_span,
                output={
                    "status": "completed",
                    "active_skill_id": outcome.active_skill_id,
                    "loaded_skills": list(outcome.loaded_skills),
                    "tool_count": len(tool_results),
                    "warning_count": len(warnings),
                    "degraded": outcome.degraded,
                },
            )
            return outcome

        with bind_agent_context(thread_id=ctx.thread_id, run_id=record.run_id), edu_agent_span(
            "turn",
            "edu_agent_orchestrator",
            **{"agent.run_id": record.run_id, "agent.role": policy.role},
        ) as turn_span, ExitStack() as skill_scope:
            set_observation_payload(
                turn_span,
                input={"message_len": len(message), "attachment_count": len(attachments or [])},
            )
            self.run_store.push_event(
                record.run_id,
                {"event": "started", "run_id": record.run_id, "role": policy.role},
            )

            for step_index in range(self.max_steps):
                if record.status == "cancelled":
                    return _cancelled()

                if budget and budget.remaining() <= 0:
                    break
                try:
                    with ExitStack() as limits:
                        if budget:
                            limits.enter_context(model_time_budget(budget.remaining()))
                        step = planner(_planner_state(step_index))
                except ModelTimeBudgetExceeded:
                    if budget is None:
                        raise
                    break
                if budget and budget.remaining() <= 0 and step.action != "respond":
                    break
                if record.status == "cancelled":
                    return _cancelled()

                if step.action == "load_skill" and step.skill_id:
                    skill = self.skill_registry.get(step.skill_id)
                    if (
                        skill is None
                        or skill.id not in policy.allowed_skills
                        or policy.role not in skill.allowed_roles
                    ):
                        tool_results.append(
                            ToolResult(
                                tool_id="agent.load_skill",
                                status="denied",
                                error_code="skill_not_permitted",
                            )
                        )
                        continue
                    skill_scope.close()
                    skill_span = skill_scope.enter_context(edu_agent_span(
                        "skill",
                        skill.id,
                        **{
                            "agent.skill_id": skill.id,
                            "agent.role": policy.role,
                            "langfuse.observation.metadata.instructions_digest": sha256(
                                skill.instructions.encode()
                            ).hexdigest(),
                        },
                    ))
                    active_skill = skill
                    record.active_skill_id = skill.id
                    if skill.id not in loaded_skills:
                        loaded_skills.append(skill.id)
                    record.loaded_skills = list(loaded_skills)
                    unlocked = set(skill.tools) & policy.all_permitted_tools
                    active_tools = set(policy.base_tools) | unlocked
                    registered_gates |= set(skill.required_gates)
                    set_observation_payload(
                        skill_span,
                        output={
                            "skill_id": skill.id,
                            "unlocked_tools": sorted(unlocked),
                            "required_gates": sorted(skill.required_gates),
                        },
                    )
                    tool_results.append(
                        ToolResult(
                            tool_id="agent.load_skill",
                            status="ok",
                            data={
                                "skill_id": skill.id,
                                "instructions": skill.instructions,
                                "unlocked_tools": sorted(unlocked),
                            },
                        )
                    )
                    self.run_store.push_event(
                        record.run_id,
                        {"event": "skill_loaded", "skill_id": skill.id},
                    )
                    continue

                spec = self.tool_registry.get_spec(step.tool_id) if step.action == "call_tool" else None
                phase = "respond" if step.action == "respond" else "write" if spec and spec.access == "command" and step.tool_id in active_tools else None
                if phase:
                    evaluation = self.gates.evaluate(registered_gates, phase=phase, candidate=step)
                    for warning in evaluation.warnings:
                        warn_dict = warning.to_warning_dict()
                        warnings.append(warn_dict)
                        self.run_store.push_event(
                            record.run_id,
                            {"event": "gate_warning", "phase": phase, **warn_dict},
                        )
                    if not evaluation.allowed:
                        feedback_items = [
                            {
                                "gate_id": o.gate_id,
                                "phase": phase,
                                "verdict": o.verdict,
                                "reason_code": o.reason_code,
                                "message": o.message,
                            }
                            for o in evaluation.blocking
                        ]
                        gate_feedback.extend(feedback_items)
                        self.run_store.push_event(
                            record.run_id,
                            {"event": "gate_blocked", "phase": phase, "reasons": feedback_items},
                        )
                        can_repair = (
                            all(o.verdict == "deny" for o in evaluation.blocking)
                            and gate_repairs < self.max_gate_repairs
                            and step_index + 1 < self.max_steps
                        )
                        if can_repair:
                            gate_repairs += 1
                            continue
                        if not self.run_store.finish(record.run_id, failure="gate_denied"):
                            return _cancelled()
                        return AgentRunOutcome(
                            record.run_id,
                            "failed",
                            "本轮核验未通过。",
                            "text",
                            active_skill.id if active_skill else None,
                            frozenset(registered_gates),
                            tuple(tool_results),
                            loaded_skills=tuple(loaded_skills),
                            warnings=tuple(warnings),
                        )

                if step.action == "call_tool":
                    if record.status == "cancelled":
                        return _cancelled()
                    with ExitStack() as limits:
                        if budget:
                            remaining = budget.remaining()
                            if remaining <= 0:
                                break
                        if step.calls:
                            has_net_read = any(
                                c.tool_id in {"web.search", "web.fetch"} for c in step.calls
                            )
                            cap = 25.0 if has_net_read else 10.0
                            seconds = min(cap, remaining) if budget else cap
                            limits.enter_context(model_time_budget(seconds))
                            results = self.executor.execute_many(
                                step.calls, ctx=ctx, policy=policy,
                                active_tools=frozenset(active_tools), timeout=seconds,
                            )
                            tool_results.extend(results)
                            self.run_store.push_event(
                                record.run_id, {"event": "reads_completed", "count": len(results)}
                            )
                            continue
                        if budget:
                            limits.enter_context(model_time_budget(remaining))
                        res = self.executor.execute(
                            tool_id=step.tool_id,
                            args=step.tool_args,
                            ctx=ctx,
                            policy=policy,
                            active_tools=frozenset(active_tools),
                        )
                    tool_results.append(res)
                    self.run_store.push_event(
                        record.run_id,
                        {
                            "event": "tool_called",
                            "tool_id": step.tool_id,
                            "status": res.status,
                            "error_code": res.error_code,
                        },
                    )
                    continue

                if step.action == "respond":
                    return _complete(step)

            # Final synthesis pass when step budget is exhausted: give planner one
            # respond-only chance to summarize completed work, artifacts, and blockers.
            if record.status == "cancelled":
                return _cancelled()
            final_step = OrchestratorStep(action="respond")
            if not budget or budget.remaining(delivery=True) > 0:
                try:
                    with ExitStack() as limits:
                        if budget:
                            limits.enter_context(model_time_budget(budget.remaining(delivery=True)))
                        final_step = planner(_planner_state(self.max_steps, force_respond=True))
                except ModelTimeBudgetExceeded:
                    if not budget:
                        raise
                if budget and budget.remaining(delivery=True) <= 0:
                    final_step = OrchestratorStep(action="respond")
            if record.status == "cancelled":
                return _cancelled()
            if final_step.action == "respond" and final_step.content.strip():
                evaluation = self.gates.evaluate(
                    registered_gates, phase="respond", candidate=final_step
                )
                for warning in evaluation.warnings:
                    warnings.append(warning.to_warning_dict())
                if evaluation.allowed:
                    return _complete(final_step, degraded=True)

            if not self.run_store.finish(record.run_id, failure="step_budget_exhausted"):
                return _cancelled()
            return AgentRunOutcome(
                run_id=record.run_id,
                status="failed",
                content="本次任务步骤超出上限，请缩小范围后重试。",
                interaction_kind="text",
                active_skill_id=active_skill.id if active_skill else None,
                registered_gates=frozenset(registered_gates),
                tool_results=tuple(tool_results),
                loaded_skills=tuple(loaded_skills),
                warnings=tuple(warnings),
                degraded=True,
            )
