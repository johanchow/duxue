"""A dedicated transactional outbox subscriber. No writes to Memory or reports."""

from datetime import timedelta
from uuid import UUID, uuid5

from app.agent_specs.definitions import load_definitions
from app.agent_specs.learning_assessment import ASSESSOR
from app.agent_specs.release_runtime import configured_call
from app.application.capabilities.tutoring.learning_assessment import (
    assess,
    observation_window,
    verified_observation,
)
from app.bootstrap.settings import settings
from app.infrastructure.persistence.models import OutboxEvent, TutoringMessage, now

EVENT = "TutoringAssessmentRequested.v1"


def enqueue(db, invocation, attempt):
    mode = settings.tutoring_assessment_mode
    if (
        mode not in {"shadow", "active"}
        or not attempt.content.strip()
        or attempt.media_urls
    ):
        return
    definitions = load_definitions()
    if ASSESSOR not in definitions.units:
        return
    # The learning fact still points at the last counted hint. Assessment
    # needs the actual feedback immediately preceding this correction.
    guide = (
        db.query(TutoringMessage)
        .filter(
            TutoringMessage.tutoring_session_id == attempt.tutoring_session_id,
            TutoringMessage.problem_id == attempt.problem_id,
            TutoringMessage.role == "assistant",
            TutoringMessage.created_at < attempt.created_at,
        )
        .order_by(TutoringMessage.created_at.desc(), TutoringMessage.id.desc())
        .first()
    )
    if (
        not guide
        or guide.safety_blocked
        or guide.evidence_kind not in {"guide", "reply"}
        or (guide.assessment_context or {}).get("thread_id") != invocation.thread_id
    ):
        return
    digest = definitions.definition_digest(ASSESSOR)
    source = {
        "ward_id": invocation.ward_id,
        "thread_id": invocation.thread_id,
        "command_id": invocation.command_id,
        "guide_id": guide.id,
        "problem_id": attempt.problem_id,
        "attempt_id": attempt.id,
        "mode": mode,
        "version": digest,
    }
    event_id = str(uuid5(UUID(attempt.id), f"{guide.id}:{digest}"))
    db.add(
        OutboxEvent(
            id=event_id,
            event_type=EVENT,
            aggregate_type="tutoring_message",
            aggregate_id=attempt.id,
            payload=source,
        )
    )


@configured_call
def process_one(db, judge=assess):
    if settings.tutoring_assessment_mode not in {"shadow", "active"}:
        return False
    event = (
        db.query(OutboxEvent)
        .filter(
            OutboxEvent.event_type == EVENT,
            OutboxEvent.status == "pending",
            OutboxEvent.available_at <= now(),
        )
        .order_by(OutboxEvent.created_at)
        .with_for_update(skip_locked=True)
        .first()
    )
    if event is None:
        db.rollback()
        return False
    source = event.payload
    definitions = load_definitions()
    if (
        ASSESSOR not in definitions.units
        or source["version"] != definitions.definition_digest(ASSESSOR)
        or source["mode"] != settings.tutoring_assessment_mode
    ):
        event.status = "skipped"
        db.commit()
        return True
    evidence = observation_window(db, source)
    if not evidence or event.attempts >= 3:
        event.status = "skipped" if not evidence else "failed"
        db.commit()
        return True
    event.attempts += 1
    event.available_at = now() + timedelta(minutes=3)
    key, token = event.id, event.attempts
    db.commit()
    try:
        progress = verified_observation(judge(evidence), evidence["after"])
        failure = None
    except Exception as exc:  # noqa: BLE001 - isolate provider failures and persist only their type.
        failure = type(exc).__name__
    event = (
        db.query(OutboxEvent)
        .filter_by(id=key, status="pending", attempts=token)
        .populate_existing()
        .with_for_update()
        .one_or_none()
    )
    if event is None:
        db.rollback()
        return True
    if failure:
        event.last_error = failure
        event.available_at = now() + timedelta(seconds=15 * 2**token)
        if token >= 3:
            event.status = "failed"
    elif observation_window(db, source, lock=True) != evidence:
        event.status = "skipped"
    else:
        attempt = db.get(TutoringMessage, source["attempt_id"])
        attempt.assessment_context = {**source, "progress": progress}
        event.status, event.published_at, event.last_error = "published", now(), None
    db.commit()
    return True
