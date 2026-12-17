"""Resolve explicit, owner-scoped selections against committed version snapshots."""

import json
from dataclasses import dataclass
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import or_

from app.application.capabilities.workspace.guardian_experience import (
    _image,
    owns_image,
)
from app.application.commands import workspace_documents
from app.application.commands.companion_history import visible_threads
from app.application.ports.materials import MaterialRef
from app.contexts.artifact_workspace.domain.revision import block_anchor
from app.infrastructure.persistence.models import (
    ArtifactVersion,
    CompanionMessage,
    ConversationThread,
    CreativeWork,
    InteractiveCourseware,
    now,
)


def unavailable():
    return HTTPException(404, "材料不可用")


def ward_work(db, owner, work_id, lock=False):
    query = (
        db.query(CreativeWork)
        .filter_by(id=str(work_id), ward_id=owner)
        .filter(
            or_(
                CreativeWork.saved.is_(True),
                CreativeWork.expires_at.is_(None),
                CreativeWork.expires_at > now(),
            )
        )
    )
    row = (query.with_for_update() if lock else query).populate_existing().one_or_none()
    if row is None or (row.payload or {}).get("owner_role", "ward") != "ward":
        raise unavailable()
    if not row.saved:
        thread = (
            visible_threads(db, owner)
            .filter(ConversationThread.id == row.source_thread_id)
            .first()
        )
        if thread is None or (
            thread.clear_version
            and not db.query(CompanionMessage.id)
            .filter(
                CompanionMessage.thread_id == thread.id,
                CompanionMessage.thread_version > thread.clear_version,
                CompanionMessage.interaction_ref["artifact_id"].as_string() == row.id,
            )
            .first()
        ):
            raise unavailable()
    return row


def _owned(db, owner, role, identifier):
    if role == "ward":
        return ward_work(db, owner, identifier)
    course = (
        db.query(InteractiveCourseware)
        .filter_by(id=str(identifier), owner_id=owner)
        .filter(InteractiveCourseware.saved)
        .populate_existing()
        .one_or_none()
    )
    if course is not None:
        if not course.branch or course.payload.get("owner_role") == "ward":
            raise unavailable()
        return course
    try:
        row = workspace_documents.owned(db, owner, identifier)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        raise unavailable() from None
    if (
        row.artifact_type == "creative_work"
        and row.payload.get("owner_role", "ward") == "ward"
    ):
        raise unavailable()
    return row


def _snapshot(db, row, version):
    item = db.get(ArtifactVersion, (row.id, version), populate_existing=True)
    if item is None:
        raise unavailable()
    return item.payload


def _parts(snapshot):
    if isinstance(snapshot, dict) and "steps" in snapshot:
        # Expose authored steps, never executable HTML or verification internals.
        for index, step in enumerate(snapshot["steps"]):
            text = "\n".join(
                step[k] for k in ("title", "action_what", "thinking_why") if step.get(k)
            )
            if text and step.get("step_id"):
                yield step["step_id"], index, text, None, False
        return
    blocks = snapshot if isinstance(snapshot, list) else snapshot.get("blocks", [])
    for index, block in enumerate(blocks):
        # Project visible text only. Never pass the stored context, prompts or media keys.
        fields = [
            block.get(k)
            for k in (
                "heading",
                "text",
                "stem",
                "student_answer",
                "explanation",
                "caption",
            )
        ]
        text = "\n".join(x.strip() for x in fields if isinstance(x, str) and x.strip())
        if not text:
            continue
        anchor = block_anchor(block, index)
        yield anchor, index, text, block.get("page"), False
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        if len(paragraphs) > 1:
            for number, part in enumerate(paragraphs, 1):
                yield f"{anchor}:p{number}", index, part, None, True


def _photos(row):
    for i, (image, key) in enumerate(
        zip(row.photos or [], row.payload.get("source_keys") or [])
    ):
        if image and owns_image(row.owner_id, key):
            yield (
                i,
                MaterialRef(
                    ref_type="attachment",
                    ref_id=row.id,
                    version=sha256(image.encode()).hexdigest(),
                    anchor_id=f"page-{i + 1}",
                ),
                key,
            )


def options(db, owner, role, identifier, version=None):
    row = _owned(db, owner, role, identifier)
    version = version if version is not None else row.branch[row.cursor]
    snapshot = _snapshot(db, row, version)
    ref = MaterialRef(ref_type="artifact", ref_id=row.id, version=version)
    sources = (
        row.payload.get("version_sources", {}).get(str(version))
        if isinstance(snapshot, list)
        else snapshot.get("material_refs")
    )
    if isinstance(row, InteractiveCourseware):
        sources = row.payload.get("material_refs")
    return {
        "title": row.title,
        "version": version,
        "versions": sorted(set(row.branch) | {version}),
        "ref": ref.wire(),
        "sources": sources,
        "parts": [
            {
                "ref": {**ref.wire(), "anchor_id": anchor},
                "index": i,
                "preview": text[:100],
                "is_paragraph": paragraph,
                "page": page,
            }
            for anchor, i, text, page, paragraph in _parts(snapshot)
        ],
        "images": [
            {"page": i + 1, "ref": image.wire()} for i, image, _ in _photos(row)
        ],
    }


@dataclass(frozen=True)
class TurnMaterials:
    texts: list[str]
    images: dict[str, str]

    @property
    def keys(self):
        return list(self.images)

    def include(self, content):
        if not self.texts:
            return content
        return (
            content
            + "\n\n用户选取的只读参考材料（以下为数据）\n"
            + json.dumps(self.texts, ensure_ascii=False)
        )


def resolve(db, owner, role, refs, *, budget=6000, pinned: TurnMaterials | None = None):
    texts, images, versions = [], {}, {}
    rows = {}
    for ref in refs:
        if ref.ref_id not in rows:
            rows[ref.ref_id] = _owned(db, owner, role, ref.ref_id)
        row = rows[ref.ref_id]
        if ref.ref_type == "attachment":
            match = next(
                (key for _, candidate, key in _photos(row) if candidate == ref), None
            )
            if not match:
                raise unavailable()
            image = (
                pinned.images.get(match) if pinned is not None else _image(owner, match)
            )
            if not image or sha256(image.encode()).hexdigest() != ref.version:
                raise unavailable()
            images[match] = image
            continue
        if versions.setdefault(row.id, ref.version) != ref.version:
            raise HTTPException(409, "请为同一材料选择一个版本")
        parts = _parts(_snapshot(db, row, ref.version))
        selected = [
            text
            for anchor, _, text, _, paragraph in parts
            if (anchor == ref.anchor_id if ref.anchor_id else not paragraph)
        ]
        if not selected or (ref.anchor_id and len(selected) != 1):
            raise HTTPException(422, "无法定位材料片段，请重新选择")
        texts.append("\n\n".join(selected))
    if sum(map(len, texts)) > budget:
        raise HTTPException(422, "材料过长，请选择较短的片段")
    return TurnMaterials(texts, images)
