"""Short transactions. Never hold row locks across model or RTC calls."""

from dataclasses import asdict

from fastapi import HTTPException

from app.application.commands.conversations import thread_for
from app.contexts.companion.domain.live_talk import (
    LiveTalkSession as Session,
)
from app.contexts.companion.domain.live_talk import (
    TalkBrief,
    TalkConflict,
)
from app.infrastructure.persistence.models import LiveTalkEvent, LiveTalkSession


def aggregate(row):
    values = dict(row.brief or {"objective": row.objective, "agreement": row.preview})
    values["context"] = tuple(values.get("context", ()))
    values["exchanges"] = tuple(tuple(pair) for pair in values.get("exchanges", ()))
    return Session(
        row.id, row.thread_id, row.status, row.review_status, TalkBrief(**values)
    )


def transition(row, change):
    try:
        state = change(aggregate(row))
    except TalkConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    row.status, row.review_status = state.status, state.review_status
    if state.brief != aggregate(row).brief:
        row.brief = asdict(state.brief)
    return state


def recent_inputs(db, parent):
    from app.infrastructure.persistence.models import (
        CompanionMessage,
        GuardianConversationTurn,
    )

    if parent.ward_id:
        source = (
            db.query(CompanionMessage.content)
            .filter_by(thread_id=parent.id, ward_id=parent.ward_id, author_type="ward")
            .filter(CompanionMessage.thread_version > parent.clear_version)
            .order_by(CompanionMessage.thread_version.desc())
        )
    else:
        source = (
            db.query(GuardianConversationTurn.content)
            .filter_by(thread_id=parent.id, generation=parent.history_generation)
            .filter(GuardianConversationTurn.position > parent.clear_version)
            .order_by(GuardianConversationTurn.position.desc())
        )
    return tuple(text[:1000] for (text,) in reversed(source.limit(4).all()) if text)


def thread(db, actor, tid, lock=False):
    return thread_for(
        db, actor_id=actor.user_id, actor_role=actor.role, thread_id=tid, lock=lock
    )


def owned(db, actor, tid, sid, lock=False):
    parent = thread(db, actor, tid, lock)
    q = db.query(LiveTalkSession).filter_by(
        id=str(sid), thread_id=parent.id, clear_version=parent.clear_version
    )
    row = (q.with_for_update() if lock else q).populate_existing().one_or_none()
    if not row:
        raise HTTPException(404, "对谈不可用")
    return row


def reserve(db, actor, tid, body):
    parent = thread(db, actor, tid, True)
    recording = bool(getattr(body, "recording", False))
    row = (
        db.query(LiveTalkSession)
        .filter_by(thread_id=parent.id, request_id=str(body.request_id))
        .first()
    )
    if row:
        brief = aggregate(row).brief
        if (
            row.clear_version != parent.clear_version
            or row.objective != body.objective
            or brief.minutes != body.minutes
            or brief.background != body.background
            or brief.include_context != body.include_context
            or brief.speech_rate != body.speech_rate
            or brief.recording != recording
            or body.review != (row.review_status != "skipped")
        ):
            raise HTTPException(409, "请重新发起对谈")
        return row, False
    row = LiveTalkSession(
        thread_id=parent.id,
        clear_version=parent.clear_version,
        request_id=str(body.request_id),
        objective=body.objective,
        brief=asdict(
            TalkBrief(
                body.objective,
                body.minutes,
                body.background,
                context=recent_inputs(db, parent) if body.include_context else (),
                include_context=body.include_context,
                speech_rate=body.speech_rate,
                recording=recording,
            )
        ),
        preview="",
        instructions="",
        status="preparing",
        review_status="pending" if body.review else "skipped",
        recording_scope="full" if recording else "none",
    )
    db.add(row)
    db.commit()
    return row, True


def reserve_message(db, row, body):
    if row.status != "active":
        raise HTTPException(409, "对谈未连接")
    event = db.get(LiveTalkEvent, (row.id, str(body.message_id)))
    if event:
        if event.content != body.content or event.speaker != "user":
            raise HTTPException(409, "消息编号冲突")
        return event, False
    event = LiveTalkEvent(
        session_id=row.id,
        event_id=str(body.message_id),
        source="board",
        speaker="user",
        content=body.content,
        status="sending",
    )
    db.add(event)
    db.commit()
    return event, True


def retry_review(db, row):
    from app.infrastructure.persistence.models import now

    retry = row.review_status == "failed"
    transition(row, lambda session: session.retry_review())
    if retry:
        row.deadline = now()
        db.commit()
    return row


def _parse_recording_object(
    audio_url: str, allowed_bucket: str, allowed_endpoint: str
) -> tuple[str, str]:
    from urllib.parse import unquote, urlparse

    if not allowed_bucket or not isinstance(audio_url, str) or not audio_url.strip():
        raise HTTPException(422, "录音存储位置无效")
    parsed = urlparse(audio_url.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    expected_bucket = allowed_bucket.lower()
    expected_endpoint = (
        urlparse(allowed_endpoint).hostname or allowed_endpoint
        if "://" in allowed_endpoint
        else allowed_endpoint
    ).lower().strip("/")

    if scheme == "oss":
        if host != expected_bucket:
            raise HTTPException(422, "录音存储位置无效")
    elif scheme in ("http", "https"):
        if expected_endpoint:
            expected_host = f"{expected_bucket}.{expected_endpoint}"
            if host != expected_host:
                raise HTTPException(422, "录音存储位置无效")
        elif not host.startswith(expected_bucket + "."):
            raise HTTPException(422, "录音存储位置无效")
    else:
        raise HTTPException(422, "录音存储位置无效")

    object_key = unquote(parsed.path.lstrip("/"))
    if (
        not object_key
        or len(object_key) > 512
        or object_key.startswith("/")
        or ".." in object_key.split("/")
    ):
        raise HTTPException(422, "录音存储位置无效")
    return allowed_bucket, object_key


def _parse_recording_duration(data: dict) -> int | None:
    raw_duration = data.get("duration")
    if isinstance(raw_duration, (int, float)) and not isinstance(raw_duration, bool):
        sec = int(raw_duration / 1000) if raw_duration > 3600 else int(raw_duration)
        if 0 <= sec <= 7200:
            return sec
    start = data.get("start_timestamp") or data.get("startTimestamp")
    end = data.get("end_timestamp") or data.get("endTimestamp")
    if (
        isinstance(start, (int, float))
        and isinstance(end, (int, float))
        and not isinstance(start, bool)
        and not isinstance(end, bool)
        and end >= start
    ):
        diff = end - start
        sec = int(diff / 1000) if start > 10**11 else int(diff)
        if 0 <= sec <= 7200:
            return sec
    return None


def receive(db, instance_id, event, data):
    import os
    from datetime import timedelta

    from app.application.commands.companion_history import history_is_visible
    from app.infrastructure.persistence.models import ConversationThread, now

    row = (
        db.query(LiveTalkSession)
        .filter_by(instance_id=instance_id)
        .with_for_update()
        .one_or_none()
    )
    if not row:
        raise HTTPException(404, "未知实例")
    parent = db.get(ConversationThread, row.thread_id)
    if (
        not parent
        or parent.deleted
        or parent.clear_version != row.clear_version
        or (parent.ward_id and not history_is_visible(db, parent.ward_id, parent.id))
    ):
        return
    if event == "agent_stop":
        if row.status != "ended":
            transition(row, lambda session: session.end())
            if row.review_status == "skipped":
                # Finish the instance transaction before acquiring the thread lock.
                db.commit()
                deliver(db, row, "实时对谈已结束。")
            row.deadline = now() + timedelta(seconds=30)
    elif event == "chat_record" and row.review_status != "skipped":
        speaker = data.get("role")
        sentence = data.get("sentence_id")
        text = data.get("text")
        if (
            speaker not in ("user", "agent")
            or type(sentence) != int
            or not (0 <= sentence < 2**63)
            or not isinstance(text, str)
            or not 0 < len(text) <= 16000
        ):
            raise HTTPException(422, "转写格式无效")
        key = f"voice:{sentence}:{speaker}"
        if not db.get(LiveTalkEvent, (row.id, key)):
            db.add(
                LiveTalkEvent(
                    session_id=row.id,
                    event_id=key,
                    source="voice",
                    speaker=speaker,
                    content=text,
                    status="submitted",
                )
            )
            if row.status == "ended" and row.review_status != "complete":
                transition(row, lambda s: s.evidence_arrived())
                row.deadline = now() + timedelta(seconds=30)
    elif event == "full_audio_record":
        if row.recording_scope != "full":
            return
        audio_url = (
            data.get("audio_url")
            or data.get("audioUrl")
            or data.get("oss_url")
            or data.get("url")
        )
        bucket, object_key = _parse_recording_object(
            audio_url,
            os.getenv("LIVE_TALK_OSS_BUCKET", "").strip(),
            os.getenv("LIVE_TALK_OSS_ENDPOINT", "").strip(),
        )
        if row.audio_object_key != object_key or row.audio_bucket != bucket:
            row.audio_bucket = bucket
            row.audio_object_key = object_key
            row.audio_duration_sec = _parse_recording_duration(data)
            row.audio_recorded_at = now()
    db.commit()


def deliver(db, row, feedback, evidence=()):
    """One immutable receipt per call. Re-check history after inference."""
    from app.infrastructure.persistence.models import (
        CompanionCommand,
        CompanionMessage,
        ConversationThread,
        GuardianConversationTurn,
        Ward,
        now,
    )

    parent = db.get(ConversationThread, row.thread_id)
    if not parent:
        return False
    if parent.ward_id:
        ward = (
            db.query(Ward)
            .filter_by(id=parent.ward_id)
            .with_for_update()
            .populate_existing()
            .one()
        )
        if ward.history_generation != parent.history_generation:
            return False
    parent = (
        db.query(ConversationThread)
        .filter_by(id=row.thread_id)
        .with_for_update()
        .populate_existing()
        .one()
    )
    if parent.deleted or parent.clear_version != row.clear_version:
        return False
    ref = {"kind": "live_talk", "session_id": row.id, "evidence": list(evidence)}
    if evidence:
        from app.application.commands.artifact_workspace import create_talk_report
        from app.infrastructure.persistence.models import LiveTalkReport

        if db.get(LiveTalkReport, row.id):
            return True
        report = create_talk_report(
            db, parent, row.id, row.objective, feedback, evidence
        )
        ref["artifact_id"] = report.id
    if parent.ward_id:
        if db.get(CompanionCommand, row.id):
            return True
        db.add(
            CompanionCommand(
                id=row.id,
                ward_id=parent.ward_id,
                thread_id=parent.id,
                payload_digest="live_talk.v1",
                result=ref,
                completed_at=now(),
            )
        )
        db.flush()
        for author, text in [("ward", row.objective), ("companion", feedback)]:
            parent.version += 1
            db.add(
                CompanionMessage(
                    ward_id=parent.ward_id,
                    thread_id=parent.id,
                    thread_version=parent.version,
                    author_type=author,
                    content=text,
                    command_id=row.id,
                    interaction_ref=ref if author == "companion" else None,
                )
            )
    else:
        if (
            db.query(GuardianConversationTurn)
            .filter_by(thread_id=parent.id, command_id=row.id)
            .first()
        ):
            return True
        parent.version += 1
        db.add(
            GuardianConversationTurn(
                id=row.id,
                thread_id=parent.id,
                generation=parent.history_generation,
                position=parent.version,
                command_id=row.id,
                mode="guardian_explain",
                content=row.objective,
                attachments=[],
                reply={"message_id": row.id, "content": feedback, "live_talk": ref},
                continuation={},
            )
        )
    return True


def report_visible(db, actor_id, role, tid, report):
    from app.application.commands.conversations import owned_threads_query
    from app.infrastructure.persistence.models import (
        ConversationThread,
        LiveTalkReport,
        now,
    )

    if not tid or report.source_thread_id != str(tid):
        return False
    return (
        owned_threads_query(db, actor_id=actor_id, actor_role=role)
        .join(LiveTalkSession, LiveTalkSession.thread_id == ConversationThread.id)
        .join(LiveTalkReport, LiveTalkReport.id == LiveTalkSession.id)
        .filter(
            ConversationThread.id == str(tid),
            ConversationThread.clear_version == LiveTalkSession.clear_version,
            LiveTalkReport.id == report.id,
            LiveTalkReport.owner_id == actor_id,
            LiveTalkReport.saved.is_(True) | (LiveTalkReport.expires_at > now()),
        )
        .first()
        is not None
    )


def reports(db, actor, tid):
    from app.infrastructure.persistence.models import (
        ArtifactVersion,
        LiveTalkReport,
        now,
    )

    parent = thread(db, actor, tid)
    rows = (
        db.query(LiveTalkReport, ArtifactVersion)
        .join(ArtifactVersion, ArtifactVersion.work_id == LiveTalkReport.id)
        .join(LiveTalkSession, LiveTalkSession.id == LiveTalkReport.id)
        .filter(
            LiveTalkReport.owner_id == actor.user_id,
            LiveTalkReport.source_thread_id == parent.id,
            LiveTalkSession.thread_id == parent.id,
            LiveTalkSession.clear_version == parent.clear_version,
            ArtifactVersion.number == 1,
            (LiveTalkReport.saved.is_(True) | (LiveTalkReport.expires_at > now())),
        )
        .order_by(LiveTalkReport.updated_at.desc())
        .limit(30)
        .all()
    )
    return [
        {
            "session_id": report.id,
            "title": report.title,
            "saved": report.saved,
            "feedback": version.pages["feedback"],
        }
        for report, version in rows
    ]


def save_report(db, actor, tid, sid):
    from app.application.commands.artifact_workspace import apply
    from app.infrastructure.persistence.models import LiveTalkReport, now

    row = owned(db, actor, tid, sid, True)
    report = (
        db.query(LiveTalkReport)
        .filter_by(id=row.id, owner_id=actor.user_id, source_thread_id=row.thread_id)
        .filter(LiveTalkReport.saved.is_(True) | (LiveTalkReport.expires_at > now()))
        .with_for_update()
        .first()
    )
    if not report:
        raise HTTPException(404, "复盘报告不可用")
    result = apply(db, report, "save")
    db.commit()
    return result
