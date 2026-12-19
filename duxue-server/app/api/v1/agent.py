"""Unified Education General Agent endpoints (/v1/agent/*)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.api.deps import (
    Principal,
    current_guardian_or_ward,
    current_ward,
    expose_turn_trace,
    get_db,
)
from app.api.schemas import WardAgentTurnRequest
from app.api.v1.companion import companion_turn
from app.api.v1.guardian_experience import ExperienceTurnRequest, execute_turn
from app.application.agent_entry.role_policy import evaluate_role_policy, normalize_role
from app.application.capabilities.workspace.education_workspace import (
    executable_catalog,
    planner_allowed_skills,
)
from app.application.commands.conversations import get_turn_result
from app.application.commands.memory import (
    FeedbackConflict,
    FeedbackTiming,
    SqlAlchemyMemoryCommandService,
    SqlAlchemyMemoryFacade,
)
from app.application.ports.stage_observation import StageObservation

router = APIRouter(prefix="/v1/agent", tags=["edu-agent"])


class FeedbackChange(BaseModel):
    timing: FeedbackTiming | None
    expected_version: int = Field(ge=0, strict=True)


@router.get("/feedback-preference")
def feedback_preference(
    actor: Annotated[Principal, Depends(current_ward)], db: Annotated[Session, Depends(get_db)],
):
    return SqlAlchemyMemoryFacade(db).feedback(actor.user_id, actor.user_id, actor.role)


@router.put("/feedback-preference")
def change_feedback(
    body: FeedbackChange, actor: Annotated[Principal, Depends(current_ward)], db: Annotated[Session, Depends(get_db)],
):
    try:
        state = SqlAlchemyMemoryCommandService(db).change_feedback(actor.user_id, body.timing, body.expected_version)
        db.commit()
        return state
    except FeedbackConflict:
        raise HTTPException(409, "偏好已更新，请重新打开后选择") from None


def _visible_skills(policy):
    return executable_catalog(policy, planner_allowed_skills())


@router.get("/materials/{artifact_id}")
def material_options(
    artifact_id: UUID, version: int | None = None,
    actor: Principal = Depends(current_guardian_or_ward), db: Session = Depends(get_db),
):
    from app.application.queries.materials import options

    if version is not None and not 1 <= version <= 2147483647:
        raise HTTPException(422, "版本无效")
    return options(db, actor.user_id, actor.role, artifact_id, version)


@router.get("/catalog")
def catalog(actor: Principal = Depends(current_guardian_or_ward)):
    role = normalize_role(actor.role)
    policy = evaluate_role_policy(role=role, context_ward_bound=False)
    return {
        "role": policy.role,
        "skills": _visible_skills(policy),
        "base_tools": sorted(policy.base_tools),
    }


class GuardianAgentTurnRequest(ExperienceTurnRequest):
    stage_observation: StageObservation | None = None


@router.post("/turns", dependencies=[Depends(expose_turn_trace)])
def run_turn(
    body: dict,
    request: Request,
    response: Response,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
):
    """Dispatch by authenticated identity and preserve each domain's wire result and SSE."""
    payload = dict(body)
    if "message" in payload and "content" not in payload:
        payload["content"] = payload.pop("message")
    hint = payload.pop("skill_hint", None)
    if hint == "edu.live_talk":
        # Explicit preview only. Starting the microphone and room requires a separate join.
        from app.api.v1.live_talk import Prepare, prepare
        try:
            tid = UUID(str(payload.pop("thread_id", "")))
            objective = payload.pop("content", "")
            request_id = payload.pop("command_id", "")
            preview = Prepare.model_validate(dict(payload, objective=objective, request_id=request_id))
        except ValueError:
            raise HTTPException(422, "请提供对话、请求编号和对谈目标") from None
        return prepare(tid, preview, actor, db)
    requested = payload.pop("requested_artifacts", [])
    artifact_skills = {
        "grading_report": "edu.worksheet_grading",
        "lesson_pack": "edu.lesson_pack",
        "interactive_courseware": "edu.interactive_courseware",
        "creative_work": "edu.creative_studio",
    }
    if (
        not isinstance(requested, list)
        or any(
            not isinstance(kind, str) or kind not in artifact_skills
            for kind in requested
        )
        or len(requested) > 3
        or len(set(requested)) != len(requested)
    ):
        raise HTTPException(422, "无效的交付类型")
    selected = tuple(
        skill for kind, skill in artifact_skills.items() if kind in requested
    )
    if selected:
        if actor.role == "ward":
            raise HTTPException(403, "成人工作台专属操作")
        if (
            hint
            or not payload.get("thread_id")
            or payload.get("mode") != "guardian_explain"
        ):
            raise HTTPException(422, "选择交付物需要成人工作对话")
        policy = evaluate_role_policy(
            role=normalize_role(actor.role), context_ward_bound=False
        )
        if not set(selected).issubset(
            entry["id"] for entry in _visible_skills(policy)
        ):
            raise HTTPException(403, "skill not permitted")
    if hint is not None:
        policy = evaluate_role_policy(
            role=normalize_role(actor.role), context_ward_bound=False
        )
        visible = {entry["id"] for entry in _visible_skills(policy)}
        if actor.role == "ward" and hint == "edu.interactive_courseware" and hint not in visible:
            raise HTTPException(501, "当前配置暂时无法制作互动演示。")
        if not isinstance(hint, str) or hint not in visible:
            raise HTTPException(403, "skill not permitted")
        if actor.role != "ward" and hint in {
            "edu.lesson_pack",
            "edu.worksheet_grading",
            "edu.creative_studio",
        } and not payload.get("thread_id"):
            raise HTTPException(422, "生成资源需要来源对话")
        if hint not in {
            "edu.homework_tutoring",
            "edu.lesson_pack",
            "edu.worksheet_grading",
            "edu.creative_studio",
            "edu.interactive_courseware",
        }:
            raise HTTPException(501, "explicit skill invocation unavailable")
    ward = actor.role == "ward"
    try:
        turn = (WardAgentTurnRequest if ward else GuardianAgentTurnRequest).model_validate(
            payload
        )
    except ValidationError as error:
        raise RequestValidationError(error.errors(include_context=False)) from error
    if ward:
        return companion_turn(turn, request, response, actor, db, skill_hint=hint)
    return execute_turn(turn, request, response, actor, db, plan=True, skill_hint=hint, requested_skills=selected)


@router.get("/threads/{thread_id}/results/{command_id}")
def final_result(
    thread_id: UUID,
    command_id: str,
    actor: Principal = Depends(current_guardian_or_ward),
    db: Session = Depends(get_db),
):
    """Recover a committed result for the currently visible conversation generation."""
    return get_turn_result(
        db,
        actor_id=actor.user_id,
        actor_role=actor.role,
        thread_id=thread_id,
        command_id=command_id,
    )
