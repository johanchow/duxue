"""Guardian-visible work-product evidence. No inference of mastery or historical links."""

import hashlib
import re
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from app.contexts.tutoring.domain.contribution import ACTIONS, ATTEMPTS, action_of
from app.infrastructure.persistence.models import (
    CompanionMessage,
    ConversationThread,
    LearningEvent,
    ObservationSettings,
    TutoringMessage,
    TutoringProblem,
    TutoringSession,
    Ward,
)


def _ward_timezone(db, ward_id: str) -> ZoneInfo:
    from app.infrastructure.i18n.locale_context import current_locale_context

    setting = db.query(ObservationSettings).filter_by(ward_id=ward_id).first()
    for source in (setting, current_locale_context()):
        if getattr(source, "timezone", None):
            try:
                return ZoneInfo(source.timezone)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return ZoneInfo("Asia/Shanghai")


def _day_messages(db, ward_id, day, problem_id=None, cutoff_at=None):
    tz = _ward_timezone(db, ward_id)
    start = datetime.combine(day, time.min, tz).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, tz).astimezone(
        timezone.utc
    )
    query = (
        db.query(TutoringMessage, TutoringProblem)
        .join(
            TutoringSession, TutoringMessage.tutoring_session_id == TutoringSession.id
        )
        .outerjoin(
            TutoringProblem,
            (TutoringMessage.problem_id == TutoringProblem.id)
            & (TutoringProblem.tutoring_session_id == TutoringSession.id),
        )
        .filter(
            TutoringSession.ward_id == ward_id,
            TutoringMessage.created_at >= start,
            TutoringMessage.created_at < end,
            TutoringMessage.safety_blocked.is_(False),
            TutoringMessage.evidence_kind.in_(
                ["question", "guide", "reply", *ATTEMPTS, *ACTIONS]
            ),
        )
    )
    if cutoff_at:
        query = query.filter(
            TutoringMessage.created_at <= cutoff_at.astimezone(timezone.utc)
        )
    if problem_id is not None:
        query = query.filter(TutoringProblem.id == problem_id)
    return [
        (m, p)
        for m, p in query.order_by(TutoringMessage.created_at, TutoringMessage.id)
        if p
        or (m.problem_id is None and m.evidence_kind in ACTIONS and m.role == "ward")
    ]


def _images(message):
    if message.role != "ward" or message.evidence_kind not in ATTEMPTS:
        return []
    return [
        item
        for item in message.media_urls or []
        if isinstance(item, dict)
        and item.get("version") == 1
        and item.get("ref")
        and item.get("key")
        and item.get("command_id")
    ]


def _group(rows):
    groups = defaultdict(list)
    problems = {}
    for message, problem in rows:
        if not problem or not (message.content.strip() or _images(message)):
            continue
        groups[problem.id].append(message)
        problems[problem.id] = problem
    return {
        key: (problems[key], messages)
        for key, messages in groups.items()
        if _guided_attempts(messages)
    }


def _guided_attempts(messages):
    guided = False
    attempts = set()
    for message in messages:
        if message.role == "assistant" and message.evidence_kind == "guide":
            guided = True
        elif guided and message.role == "ward" and message.evidence_kind in ATTEMPTS:
            attempts.add(message.id)
    return attempts


def _verified(db, ward_id, groups, cutoff_at=None):
    """Only independent, scoped checks. Competing latest verdicts remain unresolved."""
    ids = {mid for _, messages in groups.values() for mid in _guided_attempts(messages)}
    if not ids:
        return set()
    query = (
        db.query(LearningEvent)
        .filter_by(
            ward_id=ward_id,
            source="system",
            source_type="step_check",
            event_type="tutoring.step_checked",
        )
        .filter(LearningEvent.scope["message_id"].as_string().in_(ids))
    )
    if cutoff_at:
        query = query.filter(
            LearningEvent.occurred_at <= cutoff_at.astimezone(timezone.utc)
        )
    seen, checks = set(), defaultdict(set)
    for event in query.order_by(LearningEvent.source_version.desc()):
        key = event.source_type, event.source_id
        if key in seen:
            continue
        seen.add(key)
        step = event.scope.get("step_id")
        if isinstance(step, str) and step:
            checks[event.scope["message_id"], step].add(event.payload.get("verdict"))
    return {mid for (mid, _), verdicts in checks.items() if verdicts == {"verified"}}


def _summary(problem):
    return {
        "id": problem.id,
        "title": "学习过程记录",
        "status": problem.status,
        "basis": "guided_student_attempts",
    }


def list_evidence(db, ward_id, day):
    groups = _group(_day_messages(db, ward_id, day))
    return {
        "items": [
            {**_summary(problem), "title": f"学习过程记录 {index}"}
            for index, (problem, _) in reversed(list(enumerate(groups.values(), 1)))
        ]
    }


def _entry(rows, problem_id):
    entry = _group(rows).get(problem_id)
    if entry is None:
        raise HTTPException(404, "thinking process not found")
    return entry


def evidence_detail(db, ward_id, day, problem_id):
    rows = _day_messages(db, ward_id, day, problem_id)
    problem, messages = _entry(rows, problem_id)
    verified = _verified(db, ward_id, {problem_id: (problem, messages)})
    return {
        **_summary(problem),
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "kind": "attempt" if m.evidence_kind in ATTEMPTS else m.evidence_kind,
                "action": action_of(m.evidence_kind),
                "image_count": len(_images(m)),
                "verification": ("verified_step" if m.id in verified else "unverified")
                if m.evidence_kind in ATTEMPTS
                else None,
                "created_at": m.created_at,
            }
            for m in messages
        ],
    }


def evidence_image(db, ward_id, day, problem_id, message_id, index):
    from app.infrastructure.storage.object_storage import storage

    _, messages = _entry(_day_messages(db, ward_id, day, problem_id), problem_id)
    images = next((_images(m) for m in messages if m.id == message_id), [])
    missing = HTTPException(404, "image unavailable")
    if not 0 <= index < len(images):
        raise missing
    item = images[index]
    key = item["key"]
    prefix = f"ward/{ward_id}/companion/"
    if (
        not isinstance(key, str)
        or not key.startswith(prefix)
        or not re.fullmatch(
            r"(?:[a-f0-9]{32}|[a-f0-9]{64})[.](jpg|jpeg|png|webp)", key[len(prefix) :]
        )
    ):
        raise missing
    try:
        command_id = str(UUID(str(item["command_id"])))
    except ValueError:
        raise missing from None
    source = (
        db.query(CompanionMessage)
        .join(ConversationThread, CompanionMessage.thread_id == ConversationThread.id)
        .join(Ward, ConversationThread.ward_id == Ward.id)
        .filter(
            CompanionMessage.command_id == command_id,
            CompanionMessage.ward_id == ward_id,
            CompanionMessage.author_type == "ward",
            Ward.id == ward_id,
            ConversationThread.deleted.is_(False),
            ConversationThread.history_generation == Ward.history_generation,
            CompanionMessage.thread_version > ConversationThread.clear_version,
        )
        .one_or_none()
    )
    if not source or key not in source.attachment_refs:
        raise missing
    try:
        from app.infrastructure.storage.object_storage import MAX_UPLOAD_IMAGE_BYTES, read_limited_object
        raw = read_limited_object(storage, key, MAX_UPLOAD_IMAGE_BYTES)
    except Exception:  # noqa: BLE001 - provider errors may disclose the private object key.
        raise missing from None
    if "img_" + hashlib.sha256(raw).hexdigest()[:24] != item["ref"]:
        raise missing
    ext = key.rsplit(".", 1)[1]
    return raw, "image/" + ("jpeg" if ext == "jpg" else ext)


def evening_evidence(db, ward_id, day, *, cutoff_at=None):
    rows = _day_messages(db, ward_id, day, cutoff_at=cutoff_at)
    asked = {p.id for m, p in rows if p and m.evidence_kind == "question"}
    groups = _group(rows)
    verified = _verified(db, ward_id, groups, cutoff_at)
    actions = Counter(
        action_of(m.evidence_kind)
        for m, _ in rows
        if m.role == "ward" and action_of(m.evidence_kind)
    )
    return {
        "asked_count": len(asked),
        "verified_count": 0 if not asked else None,
        "verification": "verified_step"
        if verified
        else "unverified"
        if groups or actions
        else "not_observed",
        "contributions": dict(actions),
        "certificates": [
            {
                "id": pid,
                "title": "学习过程记录",
                "basis": "guided_student_attempts",
                "status": "unverified",
                "verification": "verified_step"
                if any(m.id in verified for m in messages)
                else "unverified",
            }
            for pid, (_, messages) in reversed(list(groups.items()))
        ],
        "missing_reason": "verification_source_unavailable" if asked else None,
        "source_refs": [
            {
                "problem_id": p.id if p else None,
                "message_id": m.id,
                "kind": m.evidence_kind,
                "source_version": 1,
                "verified_step": m.id in verified,
            }
            for m, p in rows
        ],
    }
