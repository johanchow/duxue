"""One leased page per tick. A page checkpoint and its visible progress commit together."""

from datetime import timedelta

from sqlalchemy import select

from app.agent_specs.definitions import load_definitions
from app.agent_specs.release_runtime import configured_call
from app.application.services.workspace import education_workspace as ws
from app.application.commands import workspace_documents
from app.infrastructure.persistence.models import (
    ConversationThread,
    GuardianConversationTurn,
    OutboxEvent,
    now,
)

EVENT = "WorksheetGradingRequested.v1"


def wake_after_commit(db, *, ward):
    """Beat can reclaim work if the broker is unavailable after commit."""
    from app.application.commands.problem_solving import schedule_after_commit

    def dispatch():
        from app.workers.celery_tasks import grade_pending_page, grade_ward_page

        task = grade_ward_page if ward else grade_pending_page
        task.apply_async(retry=False, expires=10)

    schedule_after_commit(db, "worksheet:ward" if ward else "worksheet:adult", dispatch)


def enqueue(db, thread, message_id, instruction, role):
    db.add(
        OutboxEvent(
            aggregate_type="guardian_turn",
            aggregate_id=message_id,
            event_type=EVENT,
            payload={
                "owner": thread.guardian_id,
                "thread": thread.id,
                "generation": thread.history_generation,
                "instruction": instruction,
                "role": role,
                "pages": [],
                "failures": 0,
                "digest": load_definitions().artifact_digest,
            },
        )
    )
    wake_after_commit(db, ward=False)


def _current(db, job):
    p = job.payload
    thread = db.get(ConversationThread, p["thread"], with_for_update=True)
    turn = db.get(GuardianConversationTurn, job.aggregate_id, with_for_update=True)
    if (
        not thread
        or thread.deleted
        or thread.guardian_id != p["owner"]
        or thread.history_generation != p["generation"]
        or not turn
        or turn.thread_id != thread.id
        or turn.generation != p["generation"]
        or turn.reply.get("grading_status") not in ("pending", "running")
    ):
        job.status, job.payload = "obsolete", {}
        return None
    return thread, turn


def claim(db):
    job = db.scalar(
        select(OutboxEvent)
        .where(
            OutboxEvent.event_type == EVENT,
            OutboxEvent.status.in_(("pending", "running")),
            OutboxEvent.available_at <= now(),
        )
        .order_by(OutboxEvent.available_at, OutboxEvent.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if not job:
        return None
    current = _current(db, job)
    if not current:
        return None
    _, turn = current
    p = job.payload
    # A process lost after claim also consumes one page attempt.
    if job.status == "running":
        p = {**p, "failures": p["failures"] + 1}
        job.payload = p
    if p["failures"] >= 3 or p["digest"] != load_definitions().artifact_digest:
        turn.reply = {
            **turn.reply,
            "grading_status": "failed",
            "content": f"已核对 {len(p['pages'])} 页，批改未能完成，请重新提交。",
        }
        job.status, job.payload = "failed", {}
        return None
    job.status = "running"
    job.attempts += 1
    job.available_at = now() + timedelta(minutes=6)
    return job.id, job.attempts, p, tuple(turn.attachments)


def _leased(db, key, attempt):
    job = db.get(OutboxEvent, key, with_for_update=True)
    if job and job.status == "running" and job.attempts == attempt:
        return job
    return None


@configured_call
def grade_next(factory):
    with factory.begin() as db:
        work = claim(db)
    if not work:
        return "idle"
    key, attempt, p, keys = work
    page = len(p["pages"]) + 1
    try:
        from app.application.tools.registry import (
            build_default_registries,
        )

        _, skills = build_default_registries()
        skill = skills.get("edu.worksheet_review")
        if p["role"] not in skill.allowed_roles:
            raise PermissionError("grading unavailable")
        request = {
            "request": p["instruction"],
            "skill_instructions": skill.instructions,
        }
        image = ws._image(p["owner"], keys[page - 1])
        retry = p["failures"] < 2
        if not image and retry:
            raise ValueError("missing source")
        # After two transient failures use the same manual-review projection
        # as a synchronous unreadable page. Never invent evidence for this page.
        items = ws.read_grading_page(request, page, image, retry_errors=retry)
        blocks, evidence = ws.verified_blocks(items, request=p["instruction"])
        pages = [*p["pages"], {"blocks": blocks, "evidence": list(evidence)}]
        doc = None
        if page == len(keys):
            images = tuple(ws._image(p["owner"], k) for k in keys[:-1]) + (image,)
            doc = ws.Document(
                "grading_report",
                "作业批改诊断",
                [b for result in pages for b in result["blocks"]],
                images,
                tuple(e for result in pages for e in result["evidence"]),
            )
        with factory.begin() as db:
            job = _leased(db, key, attempt)
            current = _current(db, job) if job else None
            if not current:
                return "obsolete"
            thread, turn = current
            if doc is None:
                job.payload = {**p, "pages": pages, "failures": 0}
                job.status, job.available_at, job.last_error = "pending", now(), None
                turn.reply = {
                    **turn.reply,
                    "grading_status": "running",
                    "content": f"已批改 {page}/{len(keys)} 页，正在继续核对。",
                }
                wake_after_commit(db, ward=False)
                return "progress"
            result = workspace_documents.create(
                db, doc, p["owner"], thread, list(keys), role=p["role"]
            )
            ref = {
                k: result[k]
                for k in (
                    "artifact_id",
                    "artifact_type",
                    "version",
                    "title",
                    "verification_status",
                )
            }
            turn.reply = {
                **turn.reply,
                **result,
                "artifacts": [ref],
                "grading_status": "ready",
            }
            job.status, job.published_at, job.payload, job.last_error = (
                "published",
                now(),
                {},
                None,
            )
            return "published"
    except Exception as exc:  # noqa: BLE001 - retry boundary, never persist input or provider details
        with factory.begin() as db:
            job = _leased(db, key, attempt)
            if job:
                job.payload = {**p, "failures": p["failures"] + 1}
                job.last_error = type(exc).__name__
                job.status, job.available_at = "pending", now() + timedelta(seconds=10)
        return "retry"
