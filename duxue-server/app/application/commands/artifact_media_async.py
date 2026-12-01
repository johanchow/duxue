"""Async Celery worker commit helpers preserving three-layer idempotency and CAS."""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any

from sqlalchemy.orm import Session

from app.application.commands import artifact_workspace
from app.infrastructure.persistence.models import ArtifactCommand, EduArtifact


def publish_async_artifact_revision(
    db: Session,
    *,
    artifact_id: str,
    revision_id: str,
    frozen_base_version: int,
    frozen_state_revision: int,
    candidate_payload: dict[str, Any],
) -> dict[str, Any]:
    """Commit an async worker result using revision_id deduplication and frozen CAS.

    Three-layer separation:
    1. User command idempotency is handled at API entry by (owner_id/artifact_id, command_id).
    2. Worker redelivery deduplication uses (artifact_id, f"worker:{revision_id}").
    3. Write-back concurrency guard uses frozen (base_version_no, state_revision) CAS.
    """
    worker_key = f"worker:{revision_id}"
    existing = db.get(ArtifactCommand, (str(artifact_id), worker_key))
    if existing is not None:
        return {"status": "duplicate_skipped", "result": existing.result}

    row = (
        db.query(EduArtifact)
        .filter(EduArtifact.id == str(artifact_id))
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        return {"status": "missing"}

    current_version = row.branch[row.cursor]
    if current_version != frozen_base_version or row.revision != frozen_state_revision:
        return {
            "status": "stale_rejected",
            "current_version": current_version,
            "current_revision": row.revision,
        }

    result = artifact_workspace.apply(db, row, "revise", candidate_payload)
    if isinstance(candidate_payload, dict) and candidate_payload.get("title"):
        row.title = str(candidate_payload["title"])[:80]
    digest = sha256(
        json.dumps(candidate_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    db.add(
        ArtifactCommand(
            artifact_id=row.id,
            command_id=worker_key,
            digest=digest,
            result=result,
        )
    )
    db.commit()
    return {"status": "published", "result": result}
