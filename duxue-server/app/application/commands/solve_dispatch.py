"""Durable solve requests. The solving worker polls committed rows and claims one per tick."""

from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select

from app.infrastructure.persistence.models import OutboxEvent, ProblemDossierRecord, now

EVENT = "DossierSolveRequested.v1"
LEASE = timedelta(minutes=6)


def schedule_solve(db, dossier, attachment_keys):
    if any(
        not isinstance(k, str) or len(k) > 1024 or k.startswith("data:")
        for k in attachment_keys
    ):
        raise ValueError("expected attachment keys")
    key = uuid5(
        NAMESPACE_URL, f"{EVENT}/{dossier.dossier_id}/{dossier.stem.stem_version}"
    ).hex
    existing = db.get(OutboxEvent, key)
    if existing is not None:
        if existing.status in ("running", "pending"):
            return
        existing.status = "pending"
        existing.available_at = now()
        existing.published_at = None
        existing.attempts = 0
        existing.payload = {
            **existing.payload,
            "attachment_keys": list(attachment_keys),
        }
        return
    db.add(
        OutboxEvent(
            id=key,
            event_type=EVENT,
            aggregate_type="ProblemDossier",
            aggregate_id=dossier.dossier_id,
            payload={
                "stem_version": dossier.stem.stem_version,
                "attachment_keys": list(attachment_keys),
            },
        )
    )


def claim_solve(db):
    event = db.scalar(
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
    if event is None:
        return None
    row = db.get(ProblemDossierRecord, event.aggregate_id, with_for_update=True)
    if (
        row is None
        or row.status != "pending"
        or row.scope != "ward"
        or row.stem.get("stem_version", 1) != event.payload["stem_version"]
    ):
        event.status = "obsolete"
        db.commit()
        return None
    if event.attempts >= 3:
        event.status = "failed"
        row.status = "failed"
        row.lease_until = None
        db.commit()
        return None
    event.attempts += 1
    event.status = "running"
    event.available_at = row.lease_until = now() + LEASE
    claim = (
        event.id,
        event.attempts,
        row.id,
        list(event.payload["attachment_keys"]),
        event.payload["stem_version"],
    )
    db.commit()
    return claim


def finish_solve(db, event_id, attempt):
    # The solution and acknowledgement commit together. A reclaimed worker must roll back.
    event = db.get(OutboxEvent, event_id, populate_existing=True, with_for_update=True)
    if event is None or event.status != "running" or event.attempts != attempt:
        db.rollback()
        return False
    event.status = "published"
    event.published_at = now()
    db.commit()
    return True
