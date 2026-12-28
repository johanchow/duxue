"""Reliable local worker entrypoints for the Memory & Understanding Context."""

from __future__ import annotations

import logging
from datetime import timedelta

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.application.commands.memory import (
    LearningFactRecorded,
    SqlAlchemyMemoryCommandService,
)
from app.application.commands.memory_v3 import MemoryV3CommandService, ObservationInput
from app.infrastructure.persistence.models import (
    MemoryWikiPage,
    OutboxEvent,
    Ward,
    now,
)

logger = logging.getLogger(__name__)
_MAX_FACT_ATTEMPTS = 8


def consume_pending_learning_facts(db: Session, *, limit: int = 100) -> int:
    """Consume committed Fact Outbox rows with per-event savepoint isolation and retry/dead-letter semantics.

    Each event runs in its own nested savepoint so a failure in one event never corrupts
    the session or partially commits writes. Wiki compilation is decoupled from event
    ingestion and runs asynchronously via `compile_pending_wiki_pages`.
    """
    rows = db.query(OutboxEvent).filter(
        OutboxEvent.event_type == "LearningFactRecorded.v1",
        OutboxEvent.status.in_(["pending", "retry"]),
        OutboxEvent.available_at <= now(),
    ).order_by(OutboxEvent.created_at).with_for_update(skip_locked=True).limit(limit).all()
    completed = 0
    service = SqlAlchemyMemoryCommandService(db)
    v3_service = MemoryV3CommandService(db)
    for row in rows:
        row.attempts += 1
        try:
            with db.begin_nested():
                fact = LearningFactRecorded.model_validate(row.payload)
                payload = fact.payload or {}
                if "observations" in payload and isinstance(payload["observations"], list):
                    obs_inputs = [ObservationInput.model_validate(item) for item in payload["observations"]]
                    v3_service.record_evidence_observations(
                        ward_id=fact.ward_id,
                        event_type=fact.event_type,
                        source_type=fact.source_type,
                        source_id=fact.source_id,
                        source_version=fact.source_version,
                        occurred_at=fact.occurred_at,
                        source=fact.source,
                        domain=(fact.scope or {}).get("domain", "academic"),
                        channel=(fact.scope or {}).get("channel", "independent_performance"),
                        observations=obs_inputs,
                        payload=payload,
                        evidence_refs=fact.evidence_refs,
                        visibility=fact.visibility,
                        confidence=fact.confidence,
                    )
                else:
                    service.ingest_learning_fact(fact)
                if fact.event_type == "tutoring.session_closed":
                    tutoring_session_id = str(payload.get("tutoring_session_id", ""))
                    if tutoring_session_id:
                        service.settle_tutoring_episode(tutoring_session_id)
                service.evolve_signals()
                service.rebuild_long_term_profile(fact.ward_id)
            row.status, row.published_at, row.last_error = "published", now(), None
            completed += 1
        except ValidationError as error:
            row.status, row.last_error = "dead", str(error)[:500]
        except Exception as error:  # noqa: BLE001 - record unexpected failures on the outbox row
            row.last_error = str(error)[:500]
            if row.attempts >= _MAX_FACT_ATTEMPTS:
                row.status = "dead"
            else:
                row.status = "retry"
                row.available_at = now() + timedelta(seconds=2 ** row.attempts)
    db.commit()
    return completed


def compile_pending_wiki_pages(db: Session, *, limit_owners: int = 50) -> int:
    """Async decoupled worker step: compile dirty Knowledge Wiki pages per owner with savepoint isolation."""
    owner_ids = [
        row[0]
        for row in db.query(MemoryWikiPage.owner_id)
        .filter_by(dirty=True)
        .distinct()
        .limit(limit_owners)
        .all()
    ]
    v3_service = MemoryV3CommandService(db)
    compiled_total = 0
    for oid in owner_ids:
        try:
            with db.begin_nested():
                compiled = v3_service.compile_dirty_wiki_pages(oid)
                compiled_total += len(compiled)
        except Exception:  # Leave the page dirty for the next batch.
            logger.exception("Memory Wiki compilation failed")
    db.commit()
    return compiled_total


def run_memory_maintenance(db: Session) -> dict[str, int]:
    """Scheduler entrypoint: decay/expire, archive hot episodes, rebuild views."""
    service = SqlAlchemyMemoryCommandService(db)
    changed = service.evolve_signals()
    archived = service.archive_episodic_memories()
    for ward_id in [row[0] for row in db.query(Ward.id).all()]:
        service.rebuild_long_term_profile(ward_id)
    db.commit()
    return {"signals_changed": len(changed), "episodes_archived": archived}
