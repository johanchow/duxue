"""Resolve the student route before acquiring the conversation write fence."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException

from app.agent_specs.definitions import load_definitions
from app.agent_specs.education_workspace import MainAgentStep
from app.agent_specs.runtime import notify_node_started
from app.application.agent_entry.ward_turn import WardReadResults
from app.application.ports.companion import IntentProposal, RouteDecision
from app.application.queries.run_transcript import (
    current_turn_images,
    visible_utterances,
)
from app.infrastructure.observability.telemetry import (
    agent_step_span,
    set_observation_payload,
)

_VALID_HINTS = {"tutoring"}


@dataclass(frozen=True, kw_only=True)
class WardRoute:
    decision: RouteDecision
    reads: WardReadResults
    step: MainAgentStep | None
    proposal: IntentProposal | None
    images: list | None
    window: list
    teaching_policy: str | None
    history_image_ref: str
    creative: bool
    study_controls: bool
    off_topic_sprint_id: str | None
    thinking_effort: str

    def apply_policy(self, turn, attachment_keys):
        if not (self.proposal or self.step):
            return
        if (
            not attachment_keys
            and self.history_image_ref == "none"
            and turn.get("tutoring_intent") != "compare_previous_image"
        ):
            turn["history_image_ref"] = "none"
        if self.teaching_policy:
            turn["teaching_policy"] = self.teaching_policy
            if self.teaching_policy == "pronunciation":
                turn["tutoring_intent"] = "pronunciation"
            elif turn.get("tutoring_intent") == "pronunciation":
                turn.pop("tutoring_intent")
        if self.off_topic_sprint_id:
            turn["off_topic_sprint_id"] = self.off_topic_sprint_id
        turn["thinking_effort"] = self.thinking_effort
        if self.thinking_effort == "off":
            turn["disable_thinking"] = True


def _history_window(recent):
    from app.agent_specs.image_refs import image_ref

    return [
        {
            "role": "assistant" if item.get("author") in {"assistant", "companion", "tutor"} else "user",
            "content": str(item.get("text") or "")[:400],
            **({"worksheet_counts": item["worksheet_counts"]} if item.get("worksheet_counts") else {}),
            **(
                {"image_refs": [image_ref(url) for url in item["image_urls"] if url]}
                if item.get("image_urls")
                else {}
            ),
        }
        for item in (recent or [])[-8:]
    ]


def _main_decision(step, focus_run):
    if step.finish_reason == "needs_clarification" and step.teaching_policy == "standard":
        return RouteDecision(
            target="clarify", mode="clarify", confidence=0.4, route_reason="insufficient_route_confidence"
        )
    active = getattr(focus_run, "agent_type", None)
    return RouteDecision(
        target="tutoring",
        mode="continue" if active == "tutoring" else ("handoff" if active else "start"),
        active_session_id=getattr(focus_run, "id", None),
        confidence=0.95,
        route_reason="current_turn_teaching_policy",
    )


def _switch_allowed(verifier, proposal, focus_run, content, recent, images):
    if (
        not focus_run
        or not proposal
        or proposal.intent not in _VALID_HINTS
        or proposal.intent == focus_run.agent_type
    ):
        return None
    with agent_step_span("route", "switch_confirm") as span:
        context = {
            "content": content,
            "current_agent_type": focus_run.agent_type,
            "proposed_agent_type": proposal.intent,
        }
        set_observation_payload(span, input=context)
        allowed = verifier.confirm(**context, recent_utterances=recent, current_images=images)
        set_observation_payload(span, output={"allow_switch": allowed})
        return allowed


def resolve_ward_route(
    *,
    router,
    classifier,
    switch_verifier,
    use_main_agent,
    rows,
    focus_run,
    ward_id,
    content,
    attachment_keys,
    observation,
    sprint,
    skill_hint,
    structured_command,
    route_hint,
    curriculum=None,
):
    from app.application.agent_entry.ward_turn import plan_ward_turn
    from app.infrastructure.ai.errors import ModelGatewayError

    units = load_definitions().units
    intent_schema = units["companion.intent"].output_schema
    study_controls = "study_control" in intent_schema["properties"]
    if study_controls and structured_command and structured_command["command"] != "sprint_command":
        raise HTTPException(410, "此交互已退场")
    judge_current_turn = (
        "teaching_policy" in intent_schema["required"]
        and not structured_command
        and bool(content.strip() or attachment_keys)
    )
    needs_plan = not (study_controls and structured_command) and (
        judge_current_turn or not (router.blocks_for_safety(content) or route_hint in _VALID_HINTS)
    )
    reads = WardReadResults()
    main_agent_step = proposal = None
    window = []
    with agent_step_span("route", "intent_route") as route_span:
        notify_node_started("companion.route")
        active = getattr(focus_run, "agent_type", None)
        set_observation_payload(
            route_span, input={"content": content, "route_hint": route_hint, "focus_agent_type": active}
        )
        recent = visible_utterances(rows, ward_id=ward_id) if needs_plan else []
        images = current_turn_images(ward_id, attachment_keys) if needs_plan or attachment_keys else None
        if needs_plan and use_main_agent and "edu.main-agent" in units:
            window = _history_window(recent)
            try:
                main_agent_step = plan_ward_turn(
                    content=content,
                    keys=attachment_keys,
                    owner=ward_id,
                    preloaded_images=images,
                    reads=reads,
                    locked_skill=skill_hint,
                    previous={
                        **({"curriculum_evidence": curriculum} if curriculum else {}),
                        "window": window,
                        **({"stage_observation": observation} if observation else {}),
                        **({"sprint_topic": sprint.topic} if sprint else {}),
                    },
                )
            except (ModelGatewayError, TimeoutError, ValueError):
                # The safe routing decision below must not trigger another classifier.
                route_span.set_attribute("agent.planner_unavailable", True)
        elif needs_plan:
            proposal = classifier.propose(
                content=content,
                focus_agent_type=active,
                recent_utterances=recent,
                current_images=images,
                **({"sprint_topic": sprint.topic} if sprint else {}),
            )
            if skill_hint and proposal.teaching_policy == "standard":
                proposal = proposal.model_copy(update={"creative_work": skill_hint == "edu.creative_studio"})

        if main_agent_step:
            decision = _main_decision(main_agent_step, focus_run)
            creative_work = (
                main_agent_step.action == "run_skill"
                and main_agent_step.teaching_policy == "standard"
                and main_agent_step.skill in {"edu.creative_studio", "edu.interactive_courseware"}
            )
            off_sprint_topic = main_agent_step.off_sprint_topic
            teaching_policy = main_agent_step.teaching_policy or "homework"
            history_image_ref = (
                "needed"
                if main_agent_step.source_image_refs
                or any(row.get("image_urls") or row.get("had_images") for row in recent)
                else "none"
            )
            complexity = main_agent_step.problem_complexity if teaching_policy == "homework" else None
            thinking_effort = {"direct": "off", "complex": "high"}.get(complexity, "low")
            route_span.set_attribute("agent.problem_complexity", complexity or "unspecified")
        else:
            decision = router.decide(
                content=content,
                route_hint=None if judge_current_turn else route_hint,
                focus_run=focus_run,
                proposal=None
                if judge_current_turn and proposal and not proposal.teaching_policy
                else proposal,
                current_turn_policy=judge_current_turn,
                has_image=bool(attachment_keys),
                switch_allowed=True
                if judge_current_turn
                else _switch_allowed(switch_verifier, proposal, focus_run, content, recent, images),
            )
            teaching_policy = proposal.teaching_policy if proposal else None
            history_image_ref = proposal.history_image_ref if proposal else "none"
            creative_work = proposal and proposal.creative_work
            off_sprint_topic = proposal and proposal.off_sprint_topic
            thinking_effort = proposal.thinking_effort if proposal else "low"
        if proposal or main_agent_step:
            route_span.set_attribute("agent.initial_intent", proposal.intent if proposal else decision.target)
            if teaching_policy:
                route_span.set_attribute("agent.teaching_policy", teaching_policy)
            route_span.set_attribute("agent.history_image_ref", history_image_ref)
            route_span.set_attribute("agent.tutoring_thinking_effort", thinking_effort)
        route_span.set_attribute("agent.proposed_target", decision.target)
        route_span.set_attribute("agent.proposed_mode", decision.mode)
        set_observation_payload(route_span, output=decision.model_dump(mode="json"))

    return WardRoute(
        decision=decision,
        reads=reads,
        step=main_agent_step,
        proposal=proposal,
        images=images,
        window=window,
        teaching_policy=teaching_policy,
        history_image_ref=history_image_ref,
        creative=bool(creative_work),
        study_controls=study_controls,
        off_topic_sprint_id=sprint.id if sprint and off_sprint_topic else None,
        thinking_effort=thinking_effort,
    )
