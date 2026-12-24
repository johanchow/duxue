from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta, timezone
from functools import wraps
import os
from time import perf_counter

from app.workers.redis_config import create_celery_app
from celery.schedules import crontab

from app.infrastructure.ai.inference import DashscopeInference
from app.bootstrap.settings import settings
from app.infrastructure.persistence.database import SessionLocal
from app.application.commands.memory import LearningFactRecorded, SqlAlchemyMemoryCommandService
from app.infrastructure.persistence.models import AnalysisBatch, AnalysisProfile, Device, Frame, OutboxEvent, Report, Ward, now
from app.application.commands.legacy_services import analyze_and_generate, utc_bounds
from app.infrastructure.observability.telemetry import configure_observability, record_batch, record_celery_task


configure_observability(component=os.getenv("OTEL_SERVICE_COMPONENT", "worker"))


def _observed_task(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        started = perf_counter()
        result = "success"
        try:
            return func(*args, **kwargs)
        except Exception:
            result = "error"
            raise
        finally:
            record_celery_task(task=func.__name__, result=result, duration_ms=round((perf_counter() - started) * 1000))
    return wrapped


celery_app = create_celery_app(settings)
celery_app.conf.timezone = "UTC"
celery_app.conf.beat_schedule = {
    "recover-creative-media": {"task": "duxue.recover_artifact_media", "schedule": 60.0},
    "expire-temporary-coursewares": {"task": "duxue.expire_temporary_coursewares", "schedule": 300.0},
    "expire-study-sprints": {"task":"duxue.expire_study_sprints", "schedule":15.0},
    "cleanup-gateway-orphans": {"task": "duxue.cleanup_gateway_uploads", "schedule": crontab(minute=15)},
    "submit-daily-batches": {"task": "duxue.submit_daily_batches", "schedule": crontab(hour=settings.batch_submit_hour, minute=0)},
    "poll-batches": {"task": "duxue.poll_batches", "schedule": crontab(minute="*/10")},
    "offline-devices": {"task": "duxue.mark_offline_devices", "schedule": crontab(minute="*")},
    "purge-expired-frames": {"task": "duxue.purge_expired_frames", "schedule": crontab(hour=3, minute=20)},
    "consume-creation-footprints": {"task": "duxue.consume_creation_footprints", "schedule": 120.0},
    "consume-memory-facts": {"task": "duxue.consume_memory_facts", "schedule": crontab(minute="*/2")},
    "evolve-memory-signals": {"task": "duxue.evolve_memory_signals", "schedule": crontab(hour=4, minute=10)},
}


if settings.tutoring_assessment_mode != "off":
    celery_app.conf.beat_schedule["assess-tutoring"] = {
        "task": "duxue.assess_tutoring", "schedule": 10.0,
    }


def _prompt_map(db, ward_ids: set[str]) -> dict[str, str]:
    rows = db.query(Ward, AnalysisProfile).outerjoin(AnalysisProfile, AnalysisProfile.id == Ward.analysis_profile_id).filter(Ward.id.in_(ward_ids)).all()
    return {ward.id: profile.extra_observation_prompt if profile else "" for ward, profile in rows}


@celery_app.task(name="duxue.submit_daily_batches")
@_observed_task
def submit_daily_batches(day: str | None = None) -> int:
    target = date.fromisoformat(day) if day else now().date()
    start, end = utc_bounds(target)
    db = SessionLocal()
    try:
        from app.infrastructure.persistence.models import ObservationSettings
        active_wards = db.query(ObservationSettings.ward_id).filter(ObservationSettings.enabled.is_(True) | ObservationSettings.report_enabled.is_(True))
        frames = db.query(Frame).filter(
            Frame.ward_id.not_in(active_wards), Frame.analyzed.is_(False),
            Frame.batch_id.is_(None), Frame.oss_key.is_not(None),
            Frame.captured_at >= start, Frame.captured_at < end,
        ).order_by(Frame.captured_at, Frame.id).with_for_update(skip_locked=True).all()
        if not frames:
            return 0
        client = DashscopeInference()
        ward_ids = {frame.ward_id for frame in frames}
        prompts = _prompt_map(db, ward_ids)
        batch = AnalysisBatch(batch_date=target, status="submitting", frame_count=len(frames))
        db.add(batch)
        db.flush()
        for frame in frames:
            frame.batch_id = batch.id
        # Commit the claim before the billable call. A lost reply must not release it.
        db.commit()
        batch.provider_batch_id = client.submit(frames, prompts)
        if not batch.provider_batch_id:
            raise RuntimeError(f"Missing provider ID for batch {batch.id}")
        batch.status = "submitted"
        # Publish report state and make the batch pollable in the same transaction.
        for ward_id in ward_ids:
            report = db.query(Report).filter(Report.ward_id == ward_id, Report.report_date == target).one_or_none()
            if report is None:
                db.add(Report(ward_id=ward_id, report_date=target, status="processing"))
            else:
                report.status = "processing"
        db.commit()
        record_batch(submitted=True)
        return 1
    finally: db.close()


@celery_app.task(name="duxue.poll_batches")
@_observed_task
def poll_batches() -> int:
    db = SessionLocal(); completed = 0
    try:
        pending = db.query(AnalysisBatch).filter(AnalysisBatch.status.in_(["submitted", "running"]))
        batch_ids = pending.with_entities(AnalysisBatch.id).all()
        client = DashscopeInference() if batch_ids else None
        for (batch_id,) in batch_ids:
            batch = pending.filter(AnalysisBatch.id == batch_id).with_for_update(skip_locked=True).one_or_none()
            if batch is None:
                continue
            status, results = client.retrieve(batch.provider_batch_id)
            frames = db.query(Frame).filter(Frame.batch_id == batch.id).all()
            submitted_at = batch.submitted_at.replace(tzinfo=timezone.utc) if batch.submitted_at.tzinfo is None else batch.submitted_at
            if status != "completed" and now() - submitted_at >= timedelta(hours=settings.batch_fallback_after_hours):
                prompts = _prompt_map(db, {frame.ward_id for frame in frames})
                for frame in frames:
                    if frame.id not in results: results[frame.id] = client.realtime(frame, prompts.get(frame.ward_id, ""))
                status = "completed"; batch.fallback_used = True; record_batch(fallback=True)
            if status == "completed":
                by_ward: dict[str, dict] = defaultdict(dict)
                for frame in frames:
                    if frame.id in results: by_ward[frame.ward_id][frame.id] = results[frame.id]
                for ward_id, ward_results in by_ward.items():
                    from app.infrastructure.persistence.models import ObservationSettings
                    observation = db.get(ObservationSettings, ward_id)
                    if observation and (observation.enabled or observation.report_enabled):
                        continue
                    analyze_and_generate(db, ward_id=ward_id, report_date=batch.batch_date, supplied_results=ward_results)
                batch.status = "completed"; batch.completed_at = now(); completed += 1
            elif status in {"failed", "expired", "cancelled"}: batch.status = "failed"
            else: batch.status = "running"
            db.commit()
        return completed
    finally: db.close()


@celery_app.task(name="duxue.mark_offline_devices")
@_observed_task
def mark_offline_devices() -> int:
    db = SessionLocal()
    try:
        cutoff = now() - timedelta(seconds=settings.heartbeat_timeout_seconds)
        count = db.query(Device).filter(Device.status == "online", Device.last_heartbeat_at < cutoff).update({Device.status: "offline"}, synchronize_session=False)
        db.commit(); return count
    finally: db.close()


@celery_app.task(name="duxue.purge_expired_frames")
@_observed_task
def purge_expired_frames() -> int:
    from app.infrastructure.storage.object_storage import camera_storage, storage
    db = SessionLocal()
    try:
        frames = db.query(Frame).filter(
            Frame.purge_after < now(), Frame.training_candidate.is_(False), Frame.oss_key.is_not(None),
        ).with_for_update(skip_locked=True).all()
        for frame in frames:
            (camera_storage if frame.gateway_id else storage).delete(frame.oss_key)
            # Keep structured fields for future classifier recomputation; remove only sensitive image reference.
            frame.oss_key = None
        db.commit(); return len(frames)
    finally: db.close()


@celery_app.task(name="duxue.consume_creation_footprints")
@_observed_task
def consume_creation_footprints(limit: int = 100) -> int:
    from app.application.commands.creation_footprints import consume_pending_creation_footprints
    with SessionLocal.begin() as db:
        return consume_pending_creation_footprints(db, limit=limit)


@celery_app.task(name="duxue.assess_tutoring")
@_observed_task
def assess_tutoring(limit: int = 5) -> int:
    from app.application.commands.tutoring_assessment import process_one

    with SessionLocal() as db:
        for index in range(limit):
            if not process_one(db):
                return index
    return limit


@celery_app.task(name="duxue.consume_memory_facts")
@_observed_task
def consume_memory_facts(limit: int = 100) -> int:
    """Consume versioned facts without letting Memory republish their source event."""
    db = SessionLocal(); consumed = 0
    try:
        pending = db.query(OutboxEvent).filter(
            OutboxEvent.event_type == "LearningFactRecorded.v1",
            OutboxEvent.status == "pending", OutboxEvent.available_at <= now(),
        ).order_by(OutboxEvent.created_at, OutboxEvent.id).with_for_update(skip_locked=True)
        service = SqlAlchemyMemoryCommandService(db)
        for _ in range(limit):
            row = pending.first()
            if row is None:
                break
            row.attempts += 1
            try:
                with db.begin_nested():
                    fact = LearningFactRecorded.model_validate(row.payload)
                    service.ingest_learning_fact(fact)
                    if fact.event_type == "tutoring.session_closed":
                        service.settle_tutoring_episode(fact.source_id, version=fact.source_version)
            except Exception:  # noqa: BLE001 - retain the claim while scheduling this event's retry
                row.available_at = now() + timedelta(minutes=min(60, 2 ** min(row.attempts, 6)))
                if row.attempts >= 8:
                    row.status = "failed"
            else:
                row.status = "published"
                row.published_at = now()
                consumed += 1
            db.commit()
        return consumed
    finally: db.close()


@celery_app.task(name="duxue.evolve_memory_signals")
@_observed_task
def evolve_memory_signals() -> int:
    """Apply signal lifecycle transitions, then rebuild affected profile views."""
    db = SessionLocal()
    try:
        service = SqlAlchemyMemoryCommandService(db)
        changed = service.evolve_signals()
        for ward_id in {signal.ward_id for signal in changed}:
            service.rebuild_long_term_profile(ward_id)
        db.commit()
        return len(changed)
    finally: db.close()


# `celery -A app.workers.celery_tasks worker` expects this name.
app = celery_app


@celery_app.task(name="duxue.cleanup_gateway_uploads")
@_observed_task
def cleanup_gateway_uploads() -> int:
    from app.application.commands.gateway_ingestion import CleanupGatewayUploads
    from app.infrastructure.persistence.gateway_repository import SqlCaptureRepository
    from app.infrastructure.storage.object_storage import camera_storage
    db = SessionLocal()
    try:
        return CleanupGatewayUploads(SqlCaptureRepository(db), camera_storage).run(now())
    finally:
        db.close()


@celery_app.task(name="duxue.expire_study_sprints")
@_observed_task
def expire_study_sprints():
    from app.application.commands.sprint import SprintService
    from app.infrastructure.persistence.models import Sprint
    with SessionLocal() as db:
        ward_ids = [row[0] for row in db.query(Sprint.ward_id).filter(
            Sprint.status.in_(("active", "paused", "ready"))).distinct().limit(500)]
        for ward_id in ward_ids:
            SprintService(db).current(ward_id)
            db.commit()
    return {"wards_checked":len(ward_ids)}


from app.agent_specs.release_runtime import register_worker_lifecycle
register_worker_lifecycle()


from app.workers.observation_tasks import (
    scan_observation_evidence, run_observation_jobs,
    deliver_observation_events, publish_evening_deadlines,
)
for _function in (scan_observation_evidence, run_observation_jobs,
                  deliver_observation_events, publish_evening_deadlines):
    celery_app.task(name='duxue.'+_function.__name__)(_observed_task(_function))
celery_app.conf.beat_schedule.update({
    'observation-scan': {'task': 'duxue.scan_observation_evidence', 'schedule': 15.0},
    'observation-jobs': {'task': 'duxue.run_observation_jobs', 'schedule': 5.0},
    'observation-events': {'task': 'duxue.deliver_observation_events', 'schedule': 5.0},
    'evening-deadlines': {'task': 'duxue.publish_evening_deadlines', 'schedule': 30.0},
})

from app.workers.observation_tasks import reconcile_evening_sources
celery_app.task(name='duxue.reconcile_evening_sources')(_observed_task(reconcile_evening_sources))
celery_app.conf.beat_schedule['evening-source-reconciliation'] = {
    'task': 'duxue.reconcile_evening_sources', 'schedule': 300.0,
}

from app.workers.solving_tasks import (
    SOLVE_TASK_NAME,
    SOLVING_QUEUE,
    solve_problem_dossier,
)
celery_app.task(name=SOLVE_TASK_NAME, queue=SOLVING_QUEUE, time_limit=330)(_observed_task(solve_problem_dossier))
celery_app.conf.beat_schedule["dispatch-pending-solves"] = {
    "task": SOLVE_TASK_NAME, "schedule": 5.0, "options": {"queue": SOLVING_QUEUE, "expires": 10},
}
celery_app.conf.task_routes = {
    **(celery_app.conf.task_routes or {}),
    SOLVE_TASK_NAME: {"queue": SOLVING_QUEUE},
}


@celery_app.task(name="duxue.expire_temporary_coursewares")
@_observed_task
def expire_temporary_coursewares():
    from app.application.commands.artifact_workspace import expire_temporary

    with SessionLocal() as db:
        return expire_temporary(db)


@celery_app.task(name="duxue.produce_artifact_media")
@_observed_task
def produce_artifact_media(
    *,
    artifact_id: str,
    revision_id: str,
    frozen_base_version: int,
    frozen_state_revision: int,
    candidate_payload: dict,
):
    from app.application.commands.artifact_media_async import (
        publish_async_artifact_revision,
    )

    with SessionLocal() as db:
        return publish_async_artifact_revision(
            db,
            artifact_id=artifact_id,
            revision_id=revision_id,
            frozen_base_version=frozen_base_version,
            frozen_state_revision=frozen_state_revision,
            candidate_payload=candidate_payload,
        )


@celery_app.task(name="duxue.render_creative_illustrations")
@_observed_task
def render_creative_illustrations(artifact_id: str, job_id: str):
    from app.application.commands.artifact_media_async import render_illustrations
    with SessionLocal() as db:
        return render_illustrations(db, artifact_id, job_id)


@celery_app.task(name="duxue.recover_artifact_media")
@_observed_task
def recover_artifact_media():
    from time import time
    from app.application.commands.artifact_media_async import recover_media_jobs
    with SessionLocal() as db:
        recover_media_jobs(db, render_creative_illustrations.delay, timestamp=time())


@celery_app.task(name="duxue.produce_courseware_initial", soft_time_limit=300, time_limit=360)
@_observed_task
def produce_courseware_initial(
    *,
    courseware_id: str,
    thread_id: str | None = None,
    as_child: bool = False,
    traceparent: str | None = None,
):
    from uuid import UUID

    from opentelemetry import context as otel_context
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    from app.api.v1.guardian_courseware import get_courseware_services

    _, _, orchestrator = get_courseware_services()
    ctx = (
        TraceContextTextMapPropagator().extract({"traceparent": traceparent})
        if traceparent
        else otel_context.get_current()
    )
    token = otel_context.attach(ctx)
    try:
        orchestrator.run_initial(UUID(courseware_id), thread_id=thread_id, as_child=as_child)
    finally:
        otel_context.detach(token)


@celery_app.task(name="duxue.produce_courseware_revision", soft_time_limit=300, time_limit=360)
@_observed_task
def produce_courseware_revision(
    *,
    courseware_id: str,
    revision_id: str,
    base_version_no: int,
    started_state_revision: int,
    instruction: str,
    target_step_id: str | None = None,
    allow_unverified_override: bool = False,
    thread_id: str | None = None,
    traceparent: str | None = None,
):
    from uuid import UUID

    from opentelemetry import context as otel_context
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    from app.api.v1.guardian_courseware import get_courseware_services

    _, _, orchestrator = get_courseware_services()
    ctx = (
        TraceContextTextMapPropagator().extract({"traceparent": traceparent})
        if traceparent
        else otel_context.get_current()
    )
    token = otel_context.attach(ctx)
    try:
        orchestrator.run_revision(
            courseware_id=UUID(courseware_id),
            revision_id=revision_id,
            base_version_no=base_version_no,
            started_state_revision=started_state_revision,
            instruction=instruction,
            target_step_id=target_step_id,
            allow_unverified_override=allow_unverified_override,
            thread_id=thread_id,
        )
    finally:
        otel_context.detach(token)


@celery_app.task(name="duxue.recover_live_talk")
@_observed_task
def recover_live_talk():
    from app.application.capabilities.live_talk.service import recover
    from app.bootstrap.live_talk import get_provider
    if os.getenv("LIVE_TALK_UNRECORDED_AGENT_ID"):
        with SessionLocal() as db:
            recover(db, get_provider())


celery_app.conf.beat_schedule["recover-live-talk"] = {
    "task": "duxue.recover_live_talk", "schedule": 15.0,
}


from app.workers.courseware_tasks import produce_pending_courseware

celery_app.task(name="duxue.produce_pending_courseware", soft_time_limit=300, time_limit=360)(
    _observed_task(produce_pending_courseware)
)
celery_app.conf.beat_schedule["dispatch-pending-courseware"] = {
    "task": "duxue.produce_pending_courseware", "schedule": 5.0, "options": {"expires": 10},
}


@celery_app.task(name="duxue.grade_pending_page", soft_time_limit=270, time_limit=300)
@_observed_task
def grade_pending_page():
    from app.application.commands.grading_jobs import grade_next

    return grade_next(SessionLocal)


celery_app.conf.beat_schedule["dispatch-pending-grading"] = {
    "task": "duxue.grade_pending_page", "schedule": 5.0, "options": {"expires": 10},
}
