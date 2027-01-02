"""Resolve an observation against the owner's immutable stage, never the live DOM."""

from fastapi import HTTPException
from sqlalchemy import or_

from app.application.commands.companion_history import visible_threads
from app.application.queries.materials import _snapshot, unavailable
from app.infrastructure.media.stage_state import stage_manifest
from app.infrastructure.persistence.models import (
    CompanionMessage,
    ConversationThread,
    GuardianConversationTurn,
    InteractiveCourseware,
    now,
)


def approved_for_study(source):
    return (
        source.get("ward_approved") is True
        and source.get("delivery_grade") == "verified"
        and (
            source.get("verification_status") == "verified"
            or (
                source.get("verification_scope") == "principle_demo"
                and source.get("verification_status") == "low_confidence"
            )
        )
        and bool(source.get("html_document"))
    )


def owned_stage(
    db, owner, role, identifier, version, *, lock=False, for_observation=False
):
    query = (
        db.query(InteractiveCourseware)
        .filter_by(id=str(identifier), owner_id=str(owner))
        .filter(
            InteractiveCourseware.retention_status.in_(("saved", "temporary")),
            or_(
                InteractiveCourseware.saved,
                InteractiveCourseware.expires_at.is_(None),
                InteractiveCourseware.expires_at > now(),
            ),
        )
        .populate_existing()
    )
    row = (query.with_for_update() if lock else query).one_or_none()
    ward = role == "ward"
    if row and version is None and row.branch:
        version = row.branch[row.cursor]
    if (
        row is None
        or ((row.payload or {}).get("owner_role", "guardian") == "ward") != ward
        or version not in (row.branch or [])
    ):
        raise unavailable()
    source = _snapshot(db, row, version)
    if ward and not approved_for_study(source):
        raise unavailable()
    if ward and (not row.saved or for_observation):
        thread = (
            visible_threads(db, owner)
            .filter(ConversationThread.id == row.source_thread_id)
            .first()
        )
        if (
            thread is None
            or not db.query(CompanionMessage.id)
            .filter(
                CompanionMessage.thread_id == thread.id,
                CompanionMessage.ward_id == owner,
                CompanionMessage.author_type == "companion",
                CompanionMessage.interaction_ref["artifact_type"].as_string()
                == "interactive_courseware",
                CompanionMessage.thread_version > thread.clear_version,
                CompanionMessage.interaction_ref["artifact_id"].as_string() == row.id,
                CompanionMessage.interaction_ref["version"].as_integer()
                == row.payload.get("source_version", version),
            )
            .first()
        ):
            raise unavailable()
    return row, source


def resolve_observation(db, owner, role, thread_id, observation):
    if not thread_id or str(thread_id) != str(observation.thread_id):
        raise unavailable()
    row, source = owned_stage(
        db,
        owner,
        role,
        observation.artifact_id,
        observation.version,
        for_observation=True,
    )
    if role == "ward" and str(row.source_thread_id) != str(thread_id):
        raise unavailable()
    if (
        role != "ward"
        and not db.query(GuardianConversationTurn.id)
        .join(
            ConversationThread,
            ConversationThread.id == GuardianConversationTurn.thread_id,
        )
        .filter(
            ConversationThread.id == str(thread_id),
            ConversationThread.guardian_id == str(owner),
            ConversationThread.deleted.is_(False),
            GuardianConversationTurn.generation
            == ConversationThread.history_generation,
            GuardianConversationTurn.position > ConversationThread.clear_version,
            or_(
                GuardianConversationTurn.reply["courseware_id"].as_string() == row.id,
                GuardianConversationTurn.reply["artifact_id"].as_string() == row.id,
            ),
        )
        .first()
    ):
        raise unavailable()
    manifest = stage_manifest(source.get("html_document") or "")
    teaching = source.get("teaching") or {}
    registry = {**teaching.get("controls", {}), **manifest["controls"]}
    outputs = {**teaching.get("outputs", {}), **manifest.get("outputs", {})}
    position = {}
    if observation.current_step is not None:
        steps = teaching.get("questions", {}).get(observation.subquestion_id, [])
        if observation.current_step >= len(steps):
            raise HTTPException(422, "讲解位置无效")
        position = observation.model_dump(
            include={"view", "current_step", "subquestion_id", "progress"},
            exclude_none=True,
        )
        position["step_text"] = steps[observation.current_step]["text"]
    if (
        not (position or observation.parameters or observation.observations)
        or observation.observations.keys() - outputs.keys()
    ):
        raise HTTPException(422, "画面读数无效")
    readings = {}
    for name, value in observation.parameters.items():
        spec = registry.get(name)
        if not spec or not spec["min"] <= value <= spec["max"]:
            raise HTTPException(422, "画面参数无效")
        readings[name] = {"value": value, "unit": spec["unit"]}
    result = {
        "artifact_id": str(row.id),
        "version": observation.version,
        "title": row.title[:120],
        "parameters": readings,
        **position,
        "source": "untrusted_view_state",
    }
    if observation.observations:
        result["observations"] = {
            key: {"value": value, "unit": outputs[key]}
            for key, value in observation.observations.items()
        }
    return result
