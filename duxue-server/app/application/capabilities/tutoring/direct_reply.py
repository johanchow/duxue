"""Check whether a standard Ward reply can skip the tutoring workflow."""

from app.application.capabilities.tutoring.pronunciation_guidance import (
    build_interaction,
)
from app.application.capabilities.tutoring.exit_checks import (
    _check_text_leak,
    _check_visual_leak,
)
from app.application.capabilities.tutoring.tutor_visual import SearchPhoto, describe
from app.application.ports.companion import WorkflowOutcome
from app.contexts.tutoring.domain.tutor_permit import PROTECTED_STATUSES
from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
from app.infrastructure.persistence.models import TutoringProblem, TutoringSession
from app.infrastructure.storage import object_storage


def has_protected_problem(db, invocation):
    """Scope the fast-path check to this run, never another Ward conversation."""
    session_ids = [
        ref.removeprefix("tutoring_session:")
        for ref in invocation.context_refs
        if ref.startswith("tutoring_session:")
    ]
    study_id = invocation.turn.get("study_session_id")
    if not session_ids and not study_id:
        return False
    scope = TutoringSession.id.in_(session_ids)
    if study_id:
        scope = scope | (TutoringSession.study_session_id == study_id)
    return db.query(
        db.query(TutoringProblem)
        .join(TutoringSession)
        .filter(
            scope,
            TutoringSession.ward_id == invocation.ward_id,
            TutoringProblem.status.in_(PROTECTED_STATUSES),
        )
        .exists()
    ).scalar()


def allow_cropped_reply(answer, content, images, keys):
    if not images or len(images) != len(keys) or not all(images):
        return False
    try:
        result = _check_text_leak(QwenLeakJudge(), answer, None, content, images)
    except Exception:  # noqa: BLE001 - any inconclusive check requires the protected workflow.
        return False
    return (
        isinstance(result, dict)
        and result.get("leaks") is False
        and result.get("answer_protected") is False
    )


def standard_reply(invocation, answer, reads, *, continuing):
    text = (answer or "").strip()
    visual, keys = None, []
    if reads.searcher and reads.photo_ref:
        try:
            photo = SearchPhoto.from_result(
                "参考图片", reads.searcher.photo(reads.photo_ref)
            )
            if (
                _check_visual_leak(
                    QwenLeakJudge(),
                    describe(photo),
                    None,
                    invocation.turn["content"],
                    photo=photo,
                )
                is False
            ):
                keys.append(
                    object_storage.save_reviewed_photo(invocation.ward_id, photo.jpeg)
                )
                visual = photo.model_dump(exclude_none=True)
        except (ValueError, OSError):
            visual = None
    if not text:
        text = "请看这张参考图片。" if visual else "暂时没有找到适合展示的图片。"
    return WorkflowOutcome(
        run_status="waiting_for_ward" if continuing else "closed",
        outcome_type="response",
        response=build_interaction(
            invocation=invocation,
            kind="text_visual" if visual else "text",
            text=text,
            visual=visual,
        ),
        reviewed_photo_keys=keys,
        context_refs=invocation.context_refs,
    )
