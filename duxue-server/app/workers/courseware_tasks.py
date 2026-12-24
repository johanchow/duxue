"""Recover a committed courseware command without sending source material via the broker."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

from app.infrastructure.persistence.database import SessionLocal
from app.infrastructure.persistence.models import OutboxEvent, now

EVENT = "CoursewareProductionRequested.v1"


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
    if job is None:
        return None
    job.attempts += 1
    job.status = "running"
    job.available_at = now() + timedelta(minutes=7)
    work = job.id, job.attempts, UUID(str(job.aggregate_id)), job.payload
    db.commit()
    return work


def pending(courseware, revision_id):
    if courseware is None or courseware.retention_status == "deleted":
        return False
    if not revision_id:
        return courseware.status == "drafting"
    return bool(
        courseware.active_revision
        and courseware.active_revision.revision_id == revision_id
    )


def produce_pending_courseware():
    from app.api.v1.guardian_courseware import get_courseware_services
    from app.workers.celery_tasks import (
        produce_courseware_initial,
        produce_courseware_revision,
    )

    with SessionLocal() as db:
        work = claim(db)
    if work is None:
        return "idle"
    job_id, attempt, cid, payload = work
    commands, _, _ = get_courseware_services()
    revision_id = payload.get("revision_id")
    cw = commands.production_snapshot(cid)
    status = "obsolete"
    if pending(cw, revision_id):
        if attempt > 3:
            commands.fail_production(
                courseware_id=cid,
                revision_id=revision_id,
                reason_code="production_timeout",
            )
            status = "failed"
        else:
            common = {
                "courseware_id": str(cid),
                "thread_id": payload.get("thread_id"),
                "traceparent": payload.get("traceparent"),
            }
            if revision_id:
                slot = cw.active_revision
                produce_courseware_revision.run(
                    **common,
                    revision_id=revision_id,
                    base_version_no=slot.base_version_no,
                    started_state_revision=slot.started_state_revision,
                    instruction=slot.instruction,
                    target_step_id=slot.target_step_id,
                    allow_unverified_override=payload["allow_unverified_override"],
                )
            else:
                produce_courseware_initial.run(
                    **common, as_child=payload.get("as_child", False)
                )
            if pending(commands.production_snapshot(cid), revision_id):
                raise RuntimeError("courseware_outcome_not_committed")
            status = "published"
    with SessionLocal() as db:
        job = db.get(OutboxEvent, job_id, with_for_update=True)
        if job and job.status == "running" and job.attempts == attempt:
            job.status = status
            job.published_at = now()
            db.commit()
    return status
