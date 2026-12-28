from __future__ import annotations

from app.application.commands.memory import MemoryContextRequest, SqlAlchemyMemoryFacade
from app.application.ports.companion import ContextEnvelope, ContextSpec


class ContextBuilder:
    """Builds a minimal envelope through MemoryFacade, never direct table reads."""

    def __init__(self, memory: SqlAlchemyMemoryFacade):
        self.memory = memory

    def build(
        self,
        *,
        run_id: str,
        ward_id: str,
        actor_id: str,
        actor_role: str,
        agent_type: str,
        context_refs: list[str],
        context_spec: ContextSpec | None = None,
        grade_stage: str | None = None,
        learner_action: str | None = None,
    ) -> ContextEnvelope:
        spec = context_spec or ContextSpec()
        request = MemoryContextRequest(
            ward_id=ward_id,
            actor_id=actor_id,
            actor_role=actor_role,
            use_case=agent_type,
            memory_types=spec.memory_types,
            visibility_scope={"ward", "system"},
            item_budget=spec.item_budget,
            token_budget=spec.token_budget,
        )
        session = {"learner_action": learner_action} if learner_action else {}
        bundle, timing = self.memory.tutoring_context(
            request,
            oral_practice=learner_action == "oral_expression"
            and agent_type == "tutoring",
        )
        if timing:
            session.update(
                feedback_timing=timing, current_instruction_takes_precedence=True
            )

        # Programmatically inject lightweight Knowledge Wiki INDEX.md before entering Agent Loop
        profile = dict(bundle.profile_projection) if bundle.profile_projection else None
        try:
            from app.application.queries.memory_v3 import MemoryV3QueryService

            wiki_index = MemoryV3QueryService(self.memory.db).read_wiki_index(
                actor_id=actor_id,
                actor_role=actor_role,  # type: ignore[arg-type]
                ward_id=ward_id,
            )
            if wiki_index and wiki_index.get("markdown"):
                profile = {**(profile or {}), "wiki_index": wiki_index}
        except Exception:
            # Never block conversation startup if Wiki index table is unavailable
            pass

        actor: dict = {"ward_id": ward_id, "role": actor_role}
        if grade_stage:
            actor["grade_stage"] = grade_stage
        return ContextEnvelope(
            run={
                "run_id": run_id,
                "agent_type": agent_type,
                "context_refs": context_refs,
            },
            actor=actor,
            objective={"agent_type": agent_type},
            session=session,
            evidence_refs=bundle.evidence_refs,
            signals=bundle.active_signals,
            memory=bundle.episodic_memories,
            profile=profile,
            policy={
                "version": spec.policy_version,
                "max_model_calls": spec.max_model_calls,
                "max_tool_calls": spec.max_tool_calls,
            },
            tools=[{"name": name} for name in sorted(spec.tool_allow_list)],
            truncated=bundle.truncated,
        )
