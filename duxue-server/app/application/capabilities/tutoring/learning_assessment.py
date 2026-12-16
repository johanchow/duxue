"""Read only the three visible messages around one delivered hint."""

from dataclasses import asdict

from app.agent_specs.definitions import load_definitions
from app.agent_specs.learning_assessment import ASSESSOR, Assessment
from app.application.capabilities.workspace.education_workspace import proposal
from app.application.commands.companion_history import visible_threads
from app.bootstrap.settings import settings
from app.contexts.tutoring.domain.contribution import ATTEMPTS
from app.contexts.tutoring.domain.learning_progress import (
    LearningProgress,
    UnderstandingState,
)
from app.infrastructure.persistence.models import (
    CompanionMessage,
    ConversationThread,
    TutoringMessage,
    TutoringSession,
)


def assess(evidence):
    return proposal(ASSESSOR, evidence)


def verified_observation(raw, after):
    assessment = Assessment.model_validate(raw)
    if assessment.status != "unknown" and (
        not assessment.evidence or assessment.evidence not in after
    ):
        raise ValueError("missing student quotation")
    state = UnderstandingState(assessment.demonstrated, assessment.remaining_gap)
    progress = LearningProgress(assessment.status, assessment.independence, state)
    return {**asdict(progress), "guidance": assessment.guidance}


def observation_window(db, source, *, lock=False):
    ward, thread = source["ward_id"], source["thread_id"]
    threads = visible_threads(db, ward).filter(ConversationThread.id == thread)
    # Lock only during the short final write, never during a model call.
    current = (
        (threads.with_for_update() if lock else threads)
        .populate_existing()
        .one_or_none()
    )
    if current is None:
        return None
    rows = (
        db.query(TutoringMessage)
        .join(TutoringSession)
        .filter(
            TutoringSession.ward_id == ward,
            TutoringMessage.id.in_([source["guide_id"], source["attempt_id"]]),
            TutoringMessage.problem_id == source["problem_id"],
            TutoringMessage.safety_blocked.is_(False),
        )
        .populate_existing()
        .all()
    )
    by_id = {m.id: m for m in rows}
    guide, attempt = by_id.get(source["guide_id"]), by_id.get(source["attempt_id"])
    if (
        not guide
        or not attempt
        or guide.tutoring_session_id != attempt.tutoring_session_id
        or guide.role != "assistant"
        or guide.evidence_kind not in {"guide", "reply"}
        or attempt.role != "ward"
        or attempt.evidence_kind not in ATTEMPTS
        or guide.created_at >= attempt.created_at
    ):
        return None
    # A correction can follow feedback that did not increment the hint counter.
    # Judge against that delivered feedback, never the answer to this attempt.
    feedback = (
        db.query(TutoringMessage)
        .filter(
            TutoringMessage.tutoring_session_id == attempt.tutoring_session_id,
            TutoringMessage.problem_id == attempt.problem_id,
            TutoringMessage.role == "assistant",
            TutoringMessage.created_at > guide.created_at,
            TutoringMessage.created_at < attempt.created_at,
        )
        .order_by(TutoringMessage.created_at.desc(), TutoringMessage.id.desc())
        .first()
    )
    if feedback:
        if feedback.safety_blocked or feedback.evidence_kind != "reply":
            return None
        guide = feedback
    binding = guide.assessment_context or {}
    if binding.get("thread_id") != thread:
        return None
    messages = (
        db.query(CompanionMessage)
        .filter(
            CompanionMessage.ward_id == ward,
            CompanionMessage.thread_id == thread,
            CompanionMessage.thread_version > current.clear_version,
            CompanionMessage.command_id.in_(
                [binding["command_id"], source["command_id"]]
            ),
        )
        .order_by(CompanionMessage.thread_version)
        .all()
    )
    entries = {(m.command_id, m.author_type): m for m in messages}
    before = entries.get((binding["command_id"], "ward"))
    hint = entries.get((binding["command_id"], "companion"))
    after = entries.get((source["command_id"], "ward"))
    if (
        not before
        or not hint
        or not after
        or not before.content.strip()
        or not before.thread_version < hint.thread_version < after.thread_version
        or hint.content.strip() != guide.content.strip()
        or after.content.strip() != attempt.content.strip()
        or not after.content.strip()
        or any(m.attachment_refs for m in (before, hint, after))
    ):
        return None
    return {"before": before.content, "guide": hint.content, "after": after.content}


def latest_progress(db, invocation, problem):
    if settings.tutoring_assessment_mode != "active" or not problem:
        return None
    # Order by student contribution, never by job completion time.
    latest = (
        db.query(TutoringMessage)
        .filter(
            TutoringMessage.problem_id == problem.id,
            TutoringMessage.role == "ward",
            TutoringMessage.evidence_kind.in_(ATTEMPTS),
        )
        .order_by(TutoringMessage.created_at.desc(), TutoringMessage.id.desc())
        .first()
    )
    record = (latest.assessment_context or {}) if latest else {}
    if (
        record.get("mode") != "active"
        or record.get("thread_id") != invocation.thread_id
    ):
        return None
    definitions = load_definitions()
    if ASSESSOR not in definitions.units or record.get(
        "version"
    ) != definitions.definition_digest(ASSESSOR):
        return None
    if record["ward_id"] != invocation.ward_id or not observation_window(db, record):
        return None
    value = record.get("progress")
    return value if value and value["status"] != "unknown" else None
