"""Leased Ward worksheet pages. Only approved public projections enter the checkpoint."""
from datetime import timedelta

from sqlalchemy import select

from app.agent_specs.definitions import load_definitions
from app.agent_specs.release_runtime import configured_call
from app.application.commands.grading_jobs import wake_after_commit
from app.application.queries.run_transcript import current_turn_images
from app.application.services.tutoring.worksheet_delivery import page_feedback, review_page
from app.application.services.tutoring.worksheet_read import read_page_partitioned, refine_page, submit_page
from app.bootstrap.math_engine import math_engine
from app.infrastructure.ai.client import model_time_budget
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge
from app.infrastructure.persistence.models import CompanionMessage, ConversationThread, OutboxEvent, now

EVENT = "WardWorksheetRequested.v1"


def enqueue(db, thread, command_id, total):
    db.add(OutboxEvent(aggregate_type="companion_command", aggregate_id=command_id, event_type=EVENT,
                       payload={"owner": thread.ward_id, "thread": thread.id, "total": total, "pages": [],
                                "digest": load_definitions().artifact_digest, "failures": 0}))

    wake_after_commit(db, ward=True)


def _source(db, job):
    p = job.payload
    thread = db.get(ConversationThread, p["thread"], with_for_update=True)
    row = db.scalar(select(CompanionMessage).filter_by(
        ward_id=p["owner"], command_id=job.aggregate_id, thread_id=p["thread"], author_type="ward"))
    if (not thread or thread.deleted or thread.ward_id != p["owner"] or not row
            or row.thread_version <= thread.clear_version or len(row.attachment_refs) != p["total"]):
        job.status, job.payload = "obsolete", {}
        return None
    return row


def _review(owner, key, question):
    image, = current_turn_images(owner, [key])
    if not image:
        raise ValueError("unavailable source")
    with model_time_budget(100):
        try:
            page = submit_page(image, "逐题核对这页已写出的作答，提交题号和位置。")
            page = refine_page(image, page, seconds=45)
        except (TimeoutError, ModelGatewayError, ValueError):
            page = read_page_partitioned(image, seconds=50)
            if page is None:
                raise
        marks, receipt = [], []
        text = review_page(page, image=image, question=question, previous={}, engine=math_engine(),
                           judge=QwenLeakJudge(bounded_review=True), marks=marks, receipt=receipt)
        if not text:
            raise ValueError("no approved rows")
        return page_feedback(page, text, marks, receipt)


@configured_call
def grade_next(factory):
    with factory.begin() as db:
        job = db.scalar(select(OutboxEvent).where(
            OutboxEvent.event_type == EVENT, OutboxEvent.status.in_(("pending", "running")),
            OutboxEvent.available_at <= now()).order_by(OutboxEvent.available_at, OutboxEvent.id)
            .limit(1).with_for_update(skip_locked=True))
        if not job:
            return "idle"
        row = _source(db, job)
        if not row:
            return "obsolete"
        p = job.payload
        if load_definitions().artifact_digest != p["digest"]:
            job.status = "failed"
            return "failed"
        index = len(p["pages"])
        key, question = row.attachment_refs[index], row.content
        attempt = job.attempts + 1
        jid = job.id
        failures = p["failures"] + int(job.status == "running")
        job.status, job.attempts = "running", attempt
        job.available_at = now() + timedelta(minutes=3)
        job.payload = {**p, "failures": failures}
    try:
        if failures >= 2:
            raise TimeoutError
        page = _review(p["owner"], key, question)
    except Exception:  # Worker boundary. Never expose provider errors or unapproved rows.
        page = None
    with factory.begin() as db:
        job = db.get(OutboxEvent, jid, with_for_update=True)
        if not job or job.status != "running" or job.attempts != attempt or not _source(db, job):
            return "obsolete"
        if not page and failures < 1:
            job.status, job.available_at = "pending", now() + timedelta(seconds=5)
            job.payload = {**p, "failures": failures + 1}
            return "retry"
        pages = [*p["pages"], page or {
            "text": "本页题目较多或局部较模糊，自动分区后仍未能核验。建议把这一页分成上下两半拉近重拍，或直接告诉我你想先看哪一题（如“看第 3 题”）。",
            "marks": [],
        }]
        job.payload = {**p, "pages": pages, "failures": 0}
        if len(pages) == p["total"]:
            job.status, job.published_at = "published", now()
            return "published"
        job.status, job.available_at = "pending", now()
        wake_after_commit(db, ward=True)
        return "progress"
