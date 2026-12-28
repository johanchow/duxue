"""Second, Python-owned validation layer for model I/O contracts."""

from __future__ import annotations

from jsonschema import Draft202012Validator

from app.agent_specs.definitions import ModelUnit
from app.agent_specs.education_workspace import UNITS as WORKSPACE_UNITS
from app.agent_specs.mathstage import MODELS as MATHSTAGE_UNITS

_MEMORY_EVAL_UNITS = {"evals.memory.actor", "evals.memory.judge", "evals.memory.observation"}


def validate_input(unit: ModelUnit, user: str | list[dict]) -> None:
    Draft202012Validator(unit.input_schema).validate({"user": user})
    if isinstance(user, str):
        return
    if not isinstance(user, list) or any(
        not isinstance(part, dict) or part.get("type") not in {"text", "image_url"}
        for part in user
    ):
        raise ValueError(f"{unit.id}: invalid model input parts")


def validate_output(unit: ModelUnit, payload: dict) -> None:
    if unit.id in {
        "tutoring.stem-extract", "tutoring.stem-review",
        "tutoring.blueprint-planner", "tutoring.blueprint-backup",
    } and "tool_request" in payload:
        request = payload["tool_request"]
        if (
            set(payload) != {"tool_request"}
            or not isinstance(request, dict)
            or set(request) != {"name", "args"}
            or not isinstance(request["name"], str)
            or f"tutoring.{request['name']}" not in unit.tools
            or not isinstance(request["args"], dict)
        ):
            raise ValueError(f"{unit.id}: invalid tool request")
        return
    if unit.id == "edu.lesson-author":
        # Lesson Pydantic contract is a backward-compatible superset of historical
        # Admin snapshots (supports optional visuals and empty variants on pure notes).
        WORKSPACE_UNITS[unit.id].model_validate(payload)
        return
    if unit.id in {"edu.main-agent", "edu.skill-planner"} and isinstance(
        payload.get("source_image_refs"), list
    ):
        # Models occasionally emit integer indices (e.g. [0]) for current-turn uploads;
        # align pre-schema normalization with MainAgentStep._normalize_refs / SkillChoice.
        payload["source_image_refs"] = [
            item.strip()
            for item in payload["source_image_refs"]
            if isinstance(item, str) and item.strip()
        ]
    if unit.id == "edu.main-agent":
        # MainAgentStep Pydantic contract is a backward-compatible superset of historical
        # Admin snapshots (accepts optional Ward teaching_policy while keeping extra="forbid").
        WORKSPACE_UNITS[unit.id].model_validate(payload)
        return
    schema = unit.provider_output_schema or (unit.verdict_schema if unit.kind == "gate" else unit.output_schema)
    assert schema is not None
    Draft202012Validator(schema).validate(payload)
    unit_id = unit.id
    if unit_id in {"behavior.visible-activity", "behavior.support-opportunity"}:
        from app.agent_specs.observation_contracts import IDS
        if unit_id == "behavior.visible-activity" and "RuleCell" in unit.output_schema.get("$defs", {}):
            from app.contexts.behavior_analysis.domain.reminder_rules import (
                RuleActivityResult,
            )
            RuleActivityResult.model_validate(payload)
        else:
            IDS[unit_id].model_validate(payload)
    elif unit_id in MATHSTAGE_UNITS:
        if unit_id == "courseware.plan" and unit.output_contract == "courseware.plan.output.v7":
            from app.agent_specs.mathstage import TemplateDualModeInteractionPlan

            TemplateDualModeInteractionPlan.model_validate(payload)
        elif unit_id == "courseware.plan" and unit.output_contract == "courseware.plan.output.v6":
            from app.agent_specs.mathstage import DualModeInteractionPlan

            DualModeInteractionPlan.model_validate(payload)
        elif unit_id == "courseware.plan" and unit.output_contract == "courseware.plan.output.v5":
            from app.agent_specs.mathstage import GroundingInteractionPlan

            GroundingInteractionPlan.model_validate(payload)
        elif unit_id == "courseware.plan" and unit.output_contract == "courseware.plan.output.v4":
            from app.agent_specs.mathstage import InteractionPlan

            InteractionPlan.model_validate(payload)
        elif unit_id == "courseware.plan" and unit.output_contract == "courseware.plan.output.v3":
            from app.agent_specs.mathstage import ActionCoursewarePlan

            ActionCoursewarePlan.model_validate(payload)
        elif unit_id in {"courseware.author", "courseware.author-fast"} and unit.output_contract == f"{unit_id}.output.v4":
            from app.agent_specs.mathstage import ShellHtmlDraft

            ShellHtmlDraft.model_validate(payload)
        elif unit_id == "courseware.revise" and unit.output_contract == f"{unit_id}.output.v4":
            from app.agent_specs.mathstage import ShellHtmlRevision

            ShellHtmlRevision.model_validate(payload)
        elif unit_id in {"courseware.author", "courseware.author-fast"} and unit.output_contract == f"{unit_id}.output.v3":
            from app.agent_specs.mathstage import SceneHtmlDraft

            SceneHtmlDraft.model_validate(payload)
        elif unit_id == "courseware.revise" and unit.output_contract == f"{unit_id}.output.v3":
            from app.agent_specs.mathstage import SceneHtmlRevision

            SceneHtmlRevision.model_validate(payload)
        elif unit_id == "courseware.review" and unit.output_contract == "courseware.review.output.v3":
            from app.agent_specs.mathstage import ScientificReviewResultV3

            ScientificReviewResultV3.model_validate(payload)
        elif unit_id == "courseware.review" and unit.output_contract == "courseware.review.output.v2":
            from app.agent_specs.mathstage import ScientificReviewResult

            ScientificReviewResult.model_validate(payload)
        else:
            MATHSTAGE_UNITS[unit_id].model_validate(payload)
    elif unit_id in WORKSPACE_UNITS:
        WORKSPACE_UNITS[unit_id].model_validate(payload)
    elif unit_id in {"ward.story-pages", "ward.anti_ghostwriting"}:
        pass  # Validated against the registered provider schema above.
    elif unit_id in _MEMORY_EVAL_UNITS | {"evals.semantic-judge", "tutoring.stem-extract", "tutoring.stem-review"}:
        pass  # The registered output schema above owns these contracts.
    elif unit_id in {"tutoring.blueprint-planner", "tutoring.blueprint-backup"}:
        if not isinstance(payload.get("approaches"), list):
            raise ValueError("invalid blueprint approaches")
    elif unit_id in {"tutoring.mentor-review", "tutoring.mentor-repair"}:
        pass  # Validated by the typed provider schema above.
    elif unit_id == "tutoring.mentor-explain":
        if payload.get("act") not in {"explain", "answer", "clarify", "pronounce", "safety"}:
            raise ValueError("invalid mentor explain act")
        if not isinstance(payload.get("content"), str) or not payload["content"].strip():
            raise ValueError("invalid mentor explain content")
    elif unit_id == "companion.intent":
        if payload["intent"] not in {"planning", "tutoring", "reflection", "unclear"}:
            raise ValueError("invalid intent")
        if "history_image_ref" in payload and payload["history_image_ref"] not in {"none", "needed"}:
            raise ValueError("invalid history_image_ref")
        if "thinking_effort" in payload and payload["thinking_effort"] not in {"off", "low", "medium", "high"}:
            raise ValueError("invalid thinking_effort")
        if "thinking" in payload and payload["thinking"] not in {"default", "off"}:
            raise ValueError("invalid thinking")
    elif unit_id == "companion.scene-switch":
        if type(payload["allow_switch"]) is not bool:
            raise ValueError("invalid switch verdict")
    elif unit_id == "study.sprint-intake":
        from app.application.queries.sprint_preview import SprintVoiceCandidate
        SprintVoiceCandidate.model_validate(payload)
    elif unit_id == "tutoring.turn":
        if "tool" in payload:
            if not isinstance(payload["tool"], str):
                raise ValueError("invalid tool request")
        else:
            from app.application.services.tutoring.tutor_turn import (
                TutorTurnCandidate,
            )
            TutorTurnCandidate.model_validate(payload)
    elif unit_id == "evaluation.review-aspects":
        if not all(isinstance(row, dict) for row in payload["aspects"]):
            raise ValueError("invalid review aspects")
    elif unit_id == "tutoring.image-target":
        if ("ambiguous" not in payload and "target_image_ids" not in payload):
            raise ValueError("missing image target")
    elif unit_id == "tutoring.leak-judge":
        pass  # All semantic facts are typed by provider_output_schema above.
    elif unit_id == "tutoring.visual-leak-judge":
        if type(payload["leaks"]) is not bool:
            raise ValueError("invalid leak verdict")
    else:
        raise ValueError(f"unregistered Python output contract: {unit_id}")
    if unit.kind == "gate":
        from app.agent_specs.verdicts import normalize_judge
        verdict = normalize_judge(unit_id, payload)
        Draft202012Validator(unit.verdict_schema).validate(verdict.model_dump())


def has_python_contract(unit_id: str) -> bool:
    return unit_id in MATHSTAGE_UNITS or unit_id in WORKSPACE_UNITS or unit_id in _MEMORY_EVAL_UNITS or unit_id in {
        "ward.story-pages", "ward.anti_ghostwriting",
        "behavior.visible-activity", "behavior.support-opportunity",
        "tutoring.stem-extract", "tutoring.stem-review",
        "evals.semantic-judge", "tutoring.blueprint-planner", "tutoring.blueprint-backup", "tutoring.mentor-explain",
        "tutoring.mentor-review", "tutoring.mentor-repair",
        "companion.intent", "companion.scene-switch", "planning.intake",
        "task.intake", "tutoring.turn", "evaluation.review-aspects", "study.sprint-intake",
        "tutoring.image-target", "tutoring.leak-judge", "tutoring.visual-leak-judge",
    }
