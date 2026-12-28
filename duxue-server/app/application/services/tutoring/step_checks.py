"""Publish only independent checks of this student's selected submission."""

from uuid import UUID, uuid5

from app.application.services.tutoring.observation_extractor import (
    derive_independence,
    resolve_curriculum_objective_ids,
)
from app.infrastructure.messaging.outbox import publish_learning_fact
from app.infrastructure.persistence.models import TutoringMessage, TutoringProblem


def publish_step_checks(db, *, ward_id, message, review):
    if review is None or review.conclusion == "not_checking":
        return
    current = {image["ref"] for image in message.media_urls}
    problem = db.get(TutoringProblem, message.problem_id) if message.problem_id else None
    has_prior_guide = False
    lo_ids: list[str] = []
    if problem is not None:
        has_prior_guide = (
            db.query(TutoringMessage)
            .filter(
                TutoringMessage.tutoring_session_id == problem.tutoring_session_id,
                TutoringMessage.problem_id == problem.id,
                TutoringMessage.role == "assistant",
                TutoringMessage.evidence_kind == "guide",
                TutoringMessage.safety_blocked.is_(False),
                TutoringMessage.created_at < message.created_at,
            )
            .first()
            is not None
        )
        bp = problem.internal_blueprint if isinstance(problem.internal_blueprint, dict) else {}
        cand = bp.get("objective_ids") if isinstance(bp.get("objective_ids"), list) else []
        hints = [problem.summary] if problem.summary else []
        lo_ids = resolve_curriculum_objective_ids(
            db, candidate_ids=[str(c) for c in cand], topic_hints=hints
        )

    for index, item in enumerate(review.questions):
        status = item._calculation_status
        if item.image_ref not in current or status not in {"equal", "not_equal"}:
            continue
        # Two readings of one location may disagree. Keep both source identities.
        step = uuid5(UUID(message.id), f"{item.image_ref}:{item.location}")
        payload: dict = {"verdict": "verified" if status == "equal" else "rejected"}
        if lo_ids:
            independence = derive_independence(
                hints_given=int(problem.hints_given or 0) if problem is not None else 0,
                has_prior_guide=has_prior_guide,
            )
            payload["observations"] = [
                {
                    "objective_id": lo_id,
                    "step_ref": f"step_{index}",
                    "dimension": "independence",
                    "independence": independence,
                    "outcome": "correct" if status == "equal" else "incorrect",
                }
                for lo_id in lo_ids[:2]
            ]
        publish_learning_fact(
            db,
            ward_id=ward_id,
            source_type="step_check",
            source_id=str(uuid5(step, str(index))),
            event_type="tutoring.step_checked",
            occurred_at=message.created_at,
            scope={
                "domain": "academic",
                "channel": "independent_performance",
                "message_id": message.id,
                "step_id": str(step),
                "kind": "transcribed_calculation",
            },
            payload=payload,
        )
