"""Shared immutable document version chain and retention commands."""

from app.contexts.artifact_workspace.domain.versions import (
    MAX_VERSIONS,
    active_prefix,
    move_cursor,
)
from fastapi import HTTPException
from sqlalchemy import func
from app.infrastructure.persistence.models import (
    ArtifactVersion,
    ArtifactCommand,
    EduArtifact,
    OutboxEvent,
    now,
)


def view(db, work, *, version_no=None):
    version = db.get(ArtifactVersion, (work.id, work.branch[work.cursor] if version_no is None else version_no))
    if version is None:
        raise HTTPException(404, "资源版本不可用")
    return {
        "artifact_id": work.id,
        "title": work.title,
        "saved": work.saved,
        "state_revision": work.revision,
        "version": version.number,
        "active_version": work.branch[work.cursor],
        "pages": version.pages,
        "versions": work.branch,
        "can_undo": work.cursor > 0,
        "can_redo": work.cursor + 1 < len(work.branch),
    }


def apply(db, work, action, pages=None):
    if action == "save":
        if work.saved:
            return view(db, work)
        work.saved = True
    elif action in {"undo", "redo"}:
        try:
            work.cursor = move_cursor(work.branch, work.cursor, action)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
    elif action == "revise" and pages:
        if work.cursor + 1 >= MAX_VERSIONS:
            raise HTTPException(409, "已达到单份资源的版本上限")
        latest = (
            db.query(func.max(ArtifactVersion.number))
            .filter_by(work_id=work.id)
            .scalar()
        )
        number = latest + 1
        if work.artifact_type == "interactive_courseware" and work.payload.get("owner_role") == "ward":
            pages = dict(pages, version_no=number, parent_version_no=work.branch[work.cursor])
        db.add(ArtifactVersion(work_id=work.id, number=number, pages=pages))
        sources = (work.payload or {}).get("version_sources", {})
        previous = sources.get(str(work.branch[work.cursor]))
        if previous:
            work.payload = {**work.payload, "version_sources": {**sources, str(number): previous}}
        work.branch = [*active_prefix(work.branch, work.cursor), number]
        work.cursor += 1
    else:
        raise HTTPException(409, "version operation unavailable")
    work.revision += 1
    work.expires_at = None
    if (
        (work.artifact_type == "creative_work" and work.payload.get("owner_role","ward") == "ward"
         or work.artifact_type == "interactive_courseware" and work.payload.get("owner_role") == "ward")
        and work.saved
        and action in ("save", "revise")
    ):
        db.add(
            OutboxEvent(
                aggregate_type="EduArtifact",
                aggregate_id=work.id,
                event_type="CreationFootprintRecorded.v1",
                payload={
                    "ward_id": work.owner_id,
                    "artifact_id": work.id,
                    "title": work.title,
                    "state_revision": work.revision,
                    "version": work.branch[work.cursor],
                },
            )
        )
    db.flush()
    return view(db, work)


def rename_saved(db, work, title: str):
    if not work.saved:
        raise HTTPException(409, "save work before renaming")
    cleaned = title.strip()
    if not cleaned or len(cleaned) > 80:
        raise HTTPException(422, "title must be 1 to 80 characters")
    work.title = cleaned
    work.revision += 1
    db.flush()
    return view(db, work)


def delete_saved(db, work):
    if not work.saved:
        raise HTTPException(409, "only saved work can be deleted")
    for table in (ArtifactCommand, ArtifactVersion):
        db.query(table).filter(table.work_id == work.id).delete(
            synchronize_session=False
        )
    db.delete(work)
    db.flush()


def expire_temporary(db):
    rows = (
        db.query(EduArtifact)
        .filter(
            EduArtifact.saved.is_(False),
            EduArtifact.expires_at.isnot(None),
            EduArtifact.expires_at <= now(),
        )
        .with_for_update(skip_locked=True)
        .limit(200)
        .all()
    )
    ids = [row.id for row in rows]
    if ids:
        for table in (ArtifactCommand, ArtifactVersion):
            db.query(table).filter(table.work_id.in_(ids)).delete(
                synchronize_session=False
            )
        db.query(EduArtifact).filter(EduArtifact.id.in_(ids)).delete(
            synchronize_session=False
        )
    db.commit()
    return len(ids)


def create_talk_report(db, parent, session_id, objective, feedback, evidence):
    """One version per call, created in the same transaction as its receipt."""
    from datetime import timedelta
    from app.infrastructure.persistence.models import LiveTalkReport

    work = LiveTalkReport(
        id=session_id,
        owner_id=parent.ward_id or parent.guardian_id,
        source_thread_id=parent.id,
        title="对谈复盘 · " + objective[:68],
        payload={"owner_role": "ward" if parent.ward_id else "guardian"},
        expires_at=now() + timedelta(days=7),
    )
    db.add(work)
    db.flush()
    db.add(ArtifactVersion(work_id=work.id, number=1, pages={
        "objective": objective, "feedback": feedback, "evidence": list(evidence)
    }))
    db.flush()
    return work
