"""Application commands & queries for multi-conversation ConversationThread management."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.application.commands.companion_history import lock_history, visible_threads
from app.infrastructure.persistence.artifact_tables import artifacts as coursewares
from app.infrastructure.persistence.artifact_tables import versions as artifact_versions
from app.infrastructure.persistence.models import (
    CompanionCommand,
    ConversationThread,
    GuardianConversationTurn,
    GuardianWard,
    now,
)


def owned_threads_query(db: Session, *, actor_id: str, actor_role: str):
    if actor_role == "ward":
        return visible_threads(db, actor_id)
    return db.query(ConversationThread).filter_by(guardian_id=actor_id, deleted=False)


def thread_for(
    db: Session,
    *,
    actor_id: str,
    actor_role: str,
    thread_id: UUID | str,
    lock: bool = False,
) -> ConversationThread:
    if lock and actor_role == "ward":
        lock_history(db, actor_id)
    query = owned_threads_query(db, actor_id=actor_id, actor_role=actor_role).filter(
        ConversationThread.id == str(thread_id)
    )
    row = (query.with_for_update() if lock else query).populate_existing().one_or_none()
    if row is None:
        raise HTTPException(404, "conversation unavailable")
    return row


def thread_view(row: ConversationThread) -> dict:
    return {
        "thread_id": row.id,
        "title": row.title,
        "context_ward_id": row.context_ward_id,
        "version": row.version,
        "history_generation": row.history_generation,
        "updated_at": row.updated_at,
    }


def _validate_context_ward(
    db: Session,
    *,
    actor_id: str,
    actor_role: str,
    context_ward_id: UUID | str | None,
) -> str | None:
    if context_ward_id is None:
        return None
    if actor_role == "ward":
        raise HTTPException(403, "ward cannot bind context_ward_id")
    binding = (
        db.query(GuardianWard)
        .filter_by(guardian_id=actor_id, ward_id=str(context_ward_id))
        .first()
    )
    if binding is None:
        raise HTTPException(403, "not bound to target ward")
    return str(context_ward_id)


def list_threads(
    db: Session,
    *,
    actor_id: str,
    actor_role: str,
    limit: int = 50,
    cursor: str | None = None,
) -> dict:
    page_size = max(1, min(limit, 100))
    query = owned_threads_query(db, actor_id=actor_id, actor_role=actor_role).order_by(
        ConversationThread.updated_at.desc(), ConversationThread.id.desc()
    )
    if cursor:
        try:
            timestamp, identifier = cursor.split("|")
            key = datetime.fromisoformat(timestamp)
            anchor_id = str(UUID(identifier))
        except ValueError as error:
            raise HTTPException(422, "invalid conversation cursor") from error
        query = query.filter(or_(
            ConversationThread.updated_at < key,
            (ConversationThread.updated_at == key) & (ConversationThread.id < anchor_id),
        ))
    rows = query.limit(page_size + 1).all()
    has_more = len(rows) > page_size
    page = rows[:page_size]
    next_cursor = f"{page[-1].updated_at.isoformat()}|{page[-1].id}" if has_more else None
    return {"items": [thread_view(row) for row in page], "next_cursor": next_cursor}


def create_thread(
    db: Session,
    *,
    actor_id: str,
    actor_role: str,
    title: str = "新对话",
    context_ward_id: UUID | str | None = None,
) -> dict:
    bound_ward = _validate_context_ward(
        db, actor_id=actor_id, actor_role=actor_role, context_ward_id=context_ward_id
    )
    row = ConversationThread(title=title, context_ward_id=bound_ward)
    if actor_role == "ward":
        row.history_generation = lock_history(db, actor_id).history_generation
        row.ward_id = actor_id
    else:
        row.guardian_id = actor_id
    db.add(row)
    db.commit()
    return thread_view(row)


def update_thread(
    db: Session,
    *,
    actor_id: str,
    actor_role: str,
    thread_id: UUID | str,
    title: str | None = None,
    context_ward_id: UUID | str | None = None,
    clear_context_ward: bool = False,
) -> dict:
    row = thread_for(
        db, actor_id=actor_id, actor_role=actor_role, thread_id=thread_id, lock=True
    )
    if title is not None:
        row.title = title
    if clear_context_ward:
        if actor_role == "ward":
            raise HTTPException(403, "ward cannot modify context_ward_id")
        row.context_ward_id = None
    elif context_ward_id is not None:
        row.context_ward_id = _validate_context_ward(
            db, actor_id=actor_id, actor_role=actor_role, context_ward_id=context_ward_id
        )
    db.commit()
    return thread_view(row)


def delete_thread(
    db: Session, *, actor_id: str, actor_role: str, thread_id: UUID | str
) -> None:
    if actor_role == "ward":
        lock_history(db, actor_id)
    row = (
        owned_threads_query(db, actor_id=actor_id, actor_role=actor_role)
        .filter(ConversationThread.id == str(thread_id))
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )
    if row is None:
        return
    row.deleted = True
    row.focus_run_ref = None
    row.version += 1
    db.execute(
        update(coursewares)
        .where(
            coursewares.c.source_thread_id == row.id,
            coursewares.c.retention_status == "temporary",
            coursewares.c.expires_at.is_(None),
        )
        .values(expires_at=now())
    )
    db.commit()


def clear_thread(
    db: Session, *, actor_id: str, actor_role: str, thread_id: UUID | str
) -> dict:
    row = thread_for(
        db, actor_id=actor_id, actor_role=actor_role, thread_id=thread_id, lock=True
    )
    row.version += 1
    row.clear_version = row.version
    row.focus_run_ref = None
    if actor_role != "ward":
        row.history_generation += 1
    db.execute(
        update(coursewares)
        .where(
            coursewares.c.source_thread_id == row.id,
            coursewares.c.retention_status == "temporary",
            coursewares.c.expires_at.is_(None),
        )
        .values(expires_at=now())
    )
    db.commit()
    return thread_view(row)


def get_thread_messages(
    db: Session, *, actor_id: str, actor_role: str, thread_id: UUID | str
) -> dict:
    row = thread_for(db, actor_id=actor_id, actor_role=actor_role, thread_id=thread_id)
    if actor_role == "ward":
        from app.application.queries.ward_messages import thread_messages_payload

        page = thread_messages_payload(
            db, ward_id=actor_id, thread=row, before_thread_version=None, limit=100
        )
        return {**thread_view(row), "items": page["messages"]}
    items = []
    turns = (
        db.query(GuardianConversationTurn)
        .filter_by(thread_id=row.id, generation=row.history_generation)
        .order_by(GuardianConversationTurn.position)
        .all()
    )
    keys = ["turn-" + turn.id for turn in turns]
    linked = (
        dict(
            db.execute(
                select(coursewares.c.command_id, coursewares.c.artifact_id).where(
                    coursewares.c.artifact_type == "interactive_courseware",
                    coursewares.c.owner_id == UUID(actor_id),
                    coursewares.c.command_id.in_(keys),
                    or_(
                        coursewares.c.retention_status == "saved",
                        coursewares.c.expires_at.is_(None),
                        coursewares.c.expires_at > now(),
                    ),
                )
            ).all()
        )
        if keys
        else {}
    )
    courseware_ids = {
        str(artifact_id)
        for turn in turns
        for artifact_id in [
            linked.get("turn-" + turn.id),
            turn.reply.get("courseware_id"),
            *(item.get("artifact_id") for item in (turn.reply.get("artifacts") or [])
              if item.get("artifact_type") == "interactive_courseware"),
        ]
        if artifact_id
    }
    courseware_states = {}
    if courseware_ids:
        rows = db.execute(
            select(
                coursewares.c.artifact_id,
                coursewares.c.title,
                coursewares.c.payload["prompt_text"].as_string(),
                coursewares.c.payload["status"].as_string(),
                artifact_versions.c.payload["verification_status"].as_string(),
                artifact_versions.c.payload["methodology_key"].as_string(),
                coursewares.c.payload["failure_reason"].as_string(),
            )
            .outerjoin(artifact_versions, (artifact_versions.c.artifact_id == coursewares.c.artifact_id)
                       & (artifact_versions.c.version_no == 1))
            .where(
                coursewares.c.artifact_id.in_(courseware_ids),
                coursewares.c.owner_id == actor_id,
                coursewares.c.artifact_type == "interactive_courseware",
                or_(
                    coursewares.c.retention_status == "saved",
                    coursewares.c.expires_at.is_(None),
                    coursewares.c.expires_at > now(),
                ),
            )
        )
        courseware_states = {
            str(artifact_id): {
                "artifact_id": str(artifact_id), "artifact_type": "interactive_courseware",
                "title": title or (prompt or "").strip()[:80] or "互动课件",
                "delivery_status": "ready" if verified else status,
                "version": 1 if verified else None, "verification_status": verified,
                "methodology": methodology, "failure_reason": reason,
            }
            for artifact_id, title, prompt, status, verified, methodology, reason in rows
        }
    from app.application.commands.answer_review import EVENT
    from app.infrastructure.persistence.models import OutboxEvent

    reported = set(db.scalars(select(OutboxEvent.aggregate_id).where(
        OutboxEvent.event_type == EVENT,
        OutboxEvent.aggregate_id.in_(select(GuardianConversationTurn.id).filter_by(
            thread_id=row.id, generation=row.history_generation)),
    ))) if turns else set()
    for turn in turns:
        reply = dict(turn.reply)
        if turn.id in reported:
            reply["reported"] = True
        references = list(reply.get("artifacts") or [])
        courseware_id = linked.get("turn-" + turn.id) or reply.get("courseware_id")
        if courseware_id and not any(str(ref["artifact_id"]) == str(courseware_id) for ref in references):
            references.append({"artifact_id": str(courseware_id), "artifact_type": "interactive_courseware"})
        if references:
            reply["artifacts"] = [
                {**ref, **{key: value for key, value in courseware_states.get(
                    str(ref["artifact_id"]), {"delivery_status": "unavailable"}
                ).items() if key not in {"methodology", "failure_reason"}}}
                if ref["artifact_type"] == "interactive_courseware" and not ref.get("delivery_status")
                else ref
                for ref in references
            ]
        # Older turns used a fixed start line. The card now carries the live production state.
        if courseware_id and str(courseware_id) in courseware_states:
            from app.application.agent_entry.adult_turn import _COURSEWARE_STARTED_TEXT

            state = courseware_states[str(courseware_id)]
            if state["failure_reason"]:
                reply["failure_reason"] = state["failure_reason"]
            if _COURSEWARE_STARTED_TEXT in reply.get("content", ""):
                text = {
                    "ready": "互动课件已就绪，可打开演示。",
                    "failed": "互动课件未能完成，可打开资源查看原因并重试。",
                }.get(state["delivery_status"], "正在制作互动课件。")
                if state["delivery_status"] == "ready" and state["methodology"]:
                    methodology = state["methodology"].rstrip("。.!！ ")
                    text += f" 教学思路：{methodology}。"
                reply["content"] = reply["content"].replace(_COURSEWARE_STARTED_TEXT, text)
        items.extend(
            [
                {
                    "role": "user",
                    "message_id": turn.id,
                    "mode": turn.mode,
                    "content": turn.content,
                    "attachment_keys": turn.attachments,
                },
                {
                    **reply,
                    "role": "assistant",
                    "mode": turn.mode,
                    "source_prompt": turn.content,
                    "source_keys": turn.attachments,
                    "courseware_id": courseware_id,
                },
            ]
        )
    return {**thread_view(row), "items": items}


def read_thread_source_image(
    db: Session,
    *,
    actor_id: str,
    actor_role: str,
    thread_id: UUID | str,
    message_id: UUID | str,
    index: int,
) -> tuple[bytes, str]:
    from app.application.services.workspace.guardian_experience import owns_image
    from app.infrastructure.storage.object_storage import storage

    row = thread_for(db, actor_id=actor_id, actor_role=actor_role, thread_id=thread_id)
    turn = (
        db.query(GuardianConversationTurn)
        .filter_by(
            id=str(message_id), thread_id=row.id, generation=row.history_generation
        )
        .one_or_none()
    )
    if turn is None or not 0 <= index < len(turn.attachments):
        raise HTTPException(404, "image unavailable")
    key = turn.attachments[index]
    if not owns_image(actor_id, key) or not storage.exists(key):
        raise HTTPException(404, "image unavailable")
    media_type = {"png": "image/png", "webp": "image/webp"}.get(
        key.rsplit(".", 1)[-1], "image/jpeg"
    )
    return storage.read_limited(key, 12 * 1024 * 1024), media_type


def get_turn_result(db, *, actor_id, actor_role, thread_id, command_id):
    thread = thread_for(db, thread_id=thread_id, actor_id=actor_id, actor_role=actor_role)
    if actor_role == "ward":
        try:
            key = str(UUID(command_id))
        except ValueError:
            raise HTTPException(404, "turn result unavailable")
        row = db.query(CompanionCommand).filter_by(id=key, thread_id=thread.id, ward_id=actor_id).first()
        if row and row.completed_at and row.result.get("thread_version", 0) > thread.clear_version:
            return row.result
    else:
        row = db.query(GuardianConversationTurn).filter_by(
            thread_id=thread.id, generation=thread.history_generation, command_id=command_id
        ).first()
        if row:
            return row.reply
    raise HTTPException(404, "turn result unavailable")
