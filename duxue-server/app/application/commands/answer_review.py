"""Owner-scoped corrections are review candidates, never automatic gold labels."""

from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from sqlalchemy import select

from app.application.commands.conversations import thread_for
from app.infrastructure.persistence.models import (
    ConversationThread,
    GuardianConversationTurn,
    OutboxEvent,
)

EVENT = "AnswerReviewRequested.v1"


def request_review(db, *, actor_id, actor_role, thread_id, message_id):
    if actor_role not in {"guardian", "teacher", "coach", "admin"}:
        raise HTTPException(403, "仅限成人工作台")
    thread = thread_for(
        db, actor_id=actor_id, actor_role=actor_role, thread_id=thread_id, lock=True
    )
    turn = (
        db.query(GuardianConversationTurn)
        .filter_by(
            id=str(message_id),
            thread_id=thread.id,
            generation=thread.history_generation,
        )
        .one_or_none()
    )
    if turn is None:
        raise HTTPException(404, "回复不可用")
    key = str(uuid5(NAMESPACE_URL, EVENT + "/" + str(message_id)))
    new = db.get(OutboxEvent, key) is None
    if new:
        db.add(
            OutboxEvent(
                id=key,
                aggregate_type="GuardianConversationTurn",
                aggregate_id=turn.id,
                event_type=EVENT,
                status="review",
                payload={"mode": turn.mode},
            )
        )
    prompt = turn.content
    db.commit()
    from app.infrastructure.persistence.mentor_baseline_cache import invalidate_prompt

    if new:
        invalidate_prompt(actor_id, prompt)
    return {"reported": True}


def review_candidates(db, *, inspect_id=None, review_id=None):
    """Only the current generation. No identity, URLs, images or private state in the index."""
    turn, thread = GuardianConversationTurn, ConversationThread
    stmt = (
        select(OutboxEvent.id, turn.mode, turn.attachments)
        .join(turn, turn.id == OutboxEvent.aggregate_id)
        .join(thread, thread.id == turn.thread_id)
        .where(
            OutboxEvent.event_type == EVENT,
            OutboxEvent.status == "review",
            thread.deleted.is_(False),
            turn.generation == thread.history_generation,
        )
        .order_by(OutboxEvent.created_at, OutboxEvent.id)
    )
    if review_id:
        stmt = stmt.where(OutboxEvent.id == review_id)
    if inspect_id:
        detail = db.execute(
            stmt.where(OutboxEvent.id == inspect_id).add_columns(
                turn.content, turn.reply
            )
        ).one_or_none()
        if detail:
            key, mode, attachments, question, reply = detail
            yield {
                "review_id": key,
                "mode": mode,
                "has_images": bool(attachments),
                "question": question,
                "response": reply.get("content", ""),
            }
        return
    for key, mode, attachments in db.execute(stmt):
        yield {
            "review_id": key,
            "mode": mode,
            "has_images": bool(attachments),
            "label_status": "needs_decision",
        }
