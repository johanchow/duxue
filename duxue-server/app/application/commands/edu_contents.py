"""Immutable versioned educational content facts (ContentRef store)."""

from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func

from app.contexts.artifact_workspace.domain.v2_contract import ContentKind, ContentRef
from app.infrastructure.persistence.models import EduContent


def publish_content(
    db,
    *,
    owner_id: str,
    kind: ContentKind,
    body: dict,
    source: dict | None = None,
    verification: dict | None = None,
    content_id: str | None = None,
) -> ContentRef:
    """Create v1 or append an immutable next version for an owned content item."""
    if content_id is None:
        cid = str(uuid4())
        version = 1
    else:
        cid = str(content_id)
        latest = (
            db.query(func.max(EduContent.version))
            .filter(EduContent.content_id == cid)
            .scalar()
        )
        if latest is None:
            version = 1
        else:
            existing = db.get(EduContent, (cid, latest))
            if existing is None or str(existing.owner_id) != str(owner_id):
                raise HTTPException(403, "无权更新该内容事实")
            version = int(latest) + 1

    row = EduContent(
        content_id=cid,
        version=version,
        owner_id=str(owner_id),
        kind=kind,
        body=dict(body),
        source=dict(source or {}),
        verification=dict(verification or {}),
    )
    db.add(row)
    db.flush()
    return ContentRef(content_id=cid, version=version)


def resolve_content(db, *, owner_id: str, ref: ContentRef) -> dict:
    """Resolve an exact immutable (content_id, version) with ownership check."""
    row = db.get(EduContent, (ref.content_id, ref.version))
    if row is None or str(row.owner_id) != str(owner_id):
        raise HTTPException(404, "引用的教育内容不可用")
    return {
        "content_id": row.content_id,
        "version": row.version,
        "kind": row.kind,
        "body": row.body,
        "source": row.source,
        "verification": row.verification,
        "created_at": row.created_at,
    }
