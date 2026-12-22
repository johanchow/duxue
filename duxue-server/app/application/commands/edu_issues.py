"""Immutable worksheet issue records tying printed sheets to exact versions for grading."""

from copy import deepcopy
from uuid import uuid4

from fastapi import HTTPException

from app.infrastructure.persistence.models import (
    ArtifactVersion,
    EduArtifact,
    EduIssueRecord,
)


def issue_worksheet(
    db,
    *,
    owner_id: str,
    artifact_id: str,
    version_no: int,
    audience: str = "student",
) -> dict:
    """Freeze an issued artifact version's question order and scoring rubric."""
    row = (
        db.query(EduArtifact)
        .filter(
            EduArtifact.id == str(artifact_id),
            EduArtifact.owner_id == str(owner_id),
        )
        .one_or_none()
    )
    if row is None or row.container_kind != "block_doc":
        raise HTTPException(404, "可发放的文档资源不存在")

    ver = db.get(ArtifactVersion, (row.id, int(version_no)))
    if ver is None or not isinstance(ver.payload, dict):
        raise HTTPException(404, "指定的发放版本不存在")

    blocks = ver.payload.get("blocks") or []
    question_order: list[dict] = []
    scoring_rubric: list[dict] = []
    q_index = 0
    for idx, block in enumerate(blocks):
        if block.get("kind") in {"variant_question", "quiz_item", "grading_item"}:
            q_index += 1
            block_id = str(block.get("block_id") or f"block-{idx}")
            question_order.append(
                {
                    "number": q_index,
                    "block_id": block_id,
                    "stem": str(block.get("stem") or block.get("question") or ""),
                    "content_ref": block.get("content_ref"),
                }
            )
            raw_answers = block.get("reference_answers")
            frozen_answers = deepcopy(raw_answers) if raw_answers is not None else []
            scoring_rubric.append(
                {
                    "number": q_index,
                    "block_id": block_id,
                    "reference_answers": frozen_answers,
                    "score_possible": block.get("score_possible"),
                    **(
                        {"status": block["status"]}
                        if block.get("status") is not None
                        else {}
                    ),
                    **(
                        {"needs_manual_review": bool(block["needs_manual_review"])}
                        if "needs_manual_review" in block
                        else {}
                    ),
                }
            )

    record = EduIssueRecord(
        issue_id=str(uuid4()),
        artifact_id=row.id,
        version_no=int(version_no),
        owner_id=str(owner_id),
        audience=audience,
        title=str(ver.payload.get("title") or row.title)[:80],
        question_order=question_order,
        scoring_rubric=scoring_rubric,
    )
    db.add(record)
    db.flush()
    return _serialize(record)


def resolve_issue_record(db, *, owner_id: str, issue_id: str) -> dict:
    """Resolve an immutable issue record for grading without drifting to newer drafts."""
    record = db.get(EduIssueRecord, str(issue_id))
    if record is None or str(record.owner_id) != str(owner_id):
        raise HTTPException(404, "发放记录不存在或无权访问")
    return _serialize(record)


def _serialize(record: EduIssueRecord) -> dict:
    return {
        "issue_id": record.issue_id,
        "artifact_id": record.artifact_id,
        "version_no": record.version_no,
        "audience": record.audience,
        "title": record.title,
        "question_order": record.question_order,
        "scoring_rubric": record.scoring_rubric,
        "issued_at": record.issued_at,
    }
