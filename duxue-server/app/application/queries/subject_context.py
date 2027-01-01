"""Bounded public curriculum evidence. Never keep a DB session in model context."""

from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.queries.curriculum import CurriculumQueryService
from app.infrastructure.persistence.models import (
    CurriculumMapping,
    CurriculumNode,
    CurriculumRelease,
    Ward,
)

_STAGES = {"primary": 6, "middle": 9, "high": 12, "high_school": 12}
_CURRENT = ContextVar("subject_context", default=None)
_IMAGE_SOURCE = ContextVar("subject_image_source", default=None)


@contextmanager
def teaching_context(value, *, bind=None, ward_id=None):
    token = _CURRENT.set(value)
    source = _IMAGE_SOURCE.set((bind, ward_id) if bind is not None else None)
    try:
        yield
    finally:
        _IMAGE_SOURCE.reset(source)
        _CURRENT.reset(token)


def include_transcription(text):
    """Read once after image extraction and before forking, closing SQL before model I/O."""
    source = _IMAGE_SOURCE.get()
    if not source or not text or not text.strip():
        return
    bind, ward_id = source
    with Session(bind) as reader:
        evidence = curriculum_evidence(reader, text, ward_id=ward_id)
    if evidence.get("candidates"):
        _CURRENT.set(evidence)


def context_fields():
    value = _CURRENT.get()
    return {"curriculum_evidence": value} if value else {}


def _best_match(query: str, row: CurriculumNode) -> tuple[int, int, int] | None:
    """Return (matched_len, is_title, has_guidance) when query matches title or non-domain aliases."""
    domain = str((row.standard_ref or {}).get("domain") or "").strip()
    has_guidance = 1 if (row.assessment_rubric or {}).get("teaching_guidance") else 0
    best: tuple[int, int, int] | None = None
    title = (row.title or "").strip()
    if len(title) >= 2 and title in query:
        best = (len(title), 1, has_guidance)
    for raw_alias in row.aliases or ():
        alias = str(raw_alias or "").strip()
        if len(alias) < 2 or alias == title or (domain and alias == domain):
            continue
        if alias in query:
            score = (len(alias), 0, has_guidance)
            if best is None or score > best:
                best = score
    return best


def curriculum_evidence(db, text, *, ward_id=None):
    """Title and alias recall only. A match is not an assertion about the user's intent."""
    ward = db.get(Ward, ward_id) if ward_id else None
    stage = ward.grade_stage if ward else None
    ceiling = _STAGES.get(stage)
    result = {"grade_stage": stage} if ceiling else {}
    if not text or not text.strip():
        return result
    release = CurriculumRelease
    node = CurriculumNode
    latest = (
        select(release.release_version)
        .where(release.subject == node.subject, release.status == "published")
        .order_by(release.published_at.desc(), release.release_version.desc())
        .limit(1)
        .correlate(node)
        .scalar_subquery()
    )
    query = text[:4000]
    candidates = db.scalars(
        select(node).where(
            node.release_version == latest,
            node.status == "active",
            node.level == "concept",
        )
    ).all()
    scored: list[tuple[tuple[int, int, int], str, CurriculumNode]] = []
    for row in candidates:
        score = _best_match(query, row)
        if score is not None:
            scored.append((score, row.node_key, row))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    rows = [item[2] for item in scored[:3]]
    if not rows:
        return result
    service = CurriculumQueryService(db)
    result["usage"] = (
        "按题意选用相关候选，目录命中不证明结论。主解法遵守学段，超出部分仅作标注拓展。"
        "讲解保留成立条件、参照对象和因果关系，说明类比边界。"
    )
    result["candidates"] = []
    for row in rows:
        prior = service.list_prerequisites(
            row.node_key, release_version=row.release_version, max_depth=1
        )
        item = {
            "key": row.node_key,
            "version": row.release_version,
            "title": row.title,
            "grade_range": [row.grade_start, row.grade_end],
            "extension_only": bool(ceiling and row.grade_start > ceiling),
            "description": (row.description or "")[:400],
            "standards": (row.standard_ref or {}).get("standards", [])[:3],
            "prerequisites": [edge.source_title for edge in prior if edge.source_title][
                :4
            ],
        }
        guidance = (row.assessment_rubric or {}).get("teaching_guidance")
        if guidance:
            item["guidance"] = {
                key: val for key, val in guidance.items() if key != "reviewed_by"
            }
        if ward and ward.curriculum:
            mapping = CurriculumMapping
            units = db.scalars(
                select(mapping)
                .filter_by(
                    release_version=row.release_version,
                    node_key=row.node_key,
                    edition=ward.curriculum,
                )
                .order_by(mapping.grade, mapping.term, mapping.unit_code)
                .limit(3)
            )
            item["textbook"] = [
                {
                    "edition": m.edition,
                    "grade": m.grade,
                    "term": m.term,
                    "unit": m.unit_title or m.unit_code,
                }
                for m in units
            ]
        result["candidates"].append(item)
    return result
