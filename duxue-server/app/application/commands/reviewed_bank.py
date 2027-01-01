"""Offline publisher for authored or licensed blank questions. No Ward input path."""

from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.application.ports.problem_solving import SqlProblemDossierRepository
from app.contexts.problem_solving.domain.dossier import (
    DossierConfidencePolicy,
    ProblemDossier,
    StructuredStem,
    compute_stem_fingerprint,
)
from app.contexts.tutoring.domain.blueprint import Approach, Milestone
from app.infrastructure.persistence.models import ProblemDossierRecord, now

Short = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class ReviewedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    source_type: Literal["licensed_blank", "authored"]
    source: Short
    reviewed_by: Short
    revision: int = Field(ge=1)
    subject: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=4000)
    subproblems: list[Short] = Field(default_factory=list, max_length=10)
    diagram_summary: str = Field(default="", max_length=1000)
    final_answers: dict[Short, Short] = Field(min_length=1, max_length=10)
    teaching_steps: list[Short] = Field(min_length=1, max_length=8)


def publish_question(db, item: ReviewedQuestion):
    stem = StructuredStem(
        item.subject, item.text, tuple(item.subproblems), item.diagram_summary
    )
    coverage = DossierConfidencePolicy.evaluate_subproblem_completeness(
        stem, item.final_answers
    )
    if not coverage["complete"] or set(item.final_answers) != set(
        item.subproblems or ["main"]
    ):
        raise ValueError("bank_answer_coverage")
    key = str(uuid5(NAMESPACE_URL, "duxue:bank:" + compute_stem_fingerprint(stem)))
    repo = SqlProblemDossierRepository(db)
    row = db.get(
        ProblemDossierRecord, key, with_for_update=True, populate_existing=True
    )
    existing = repo.to_domain(row) if row else None
    evidence = {
        "bank_matched": True,
        "source_type": item.source_type,
        "source": item.source,
        "reviewed_by": item.reviewed_by,
        "revision": item.revision,
        "subproblem_completeness": coverage,
    }
    method = Approach(
        id="reviewed",
        name="审定解法",
        milestones=tuple(
            Milestone(id=f"step{i}", goal=step)
            for i, step in enumerate(item.teaching_steps, 1)
        ),
    )
    if existing:
        if existing.scope != "bank" or existing.stem != stem:
            raise ValueError("bank_identity_conflict")
        if (
            existing.evidence == evidence
            and existing.final_answers == item.final_answers
            and existing.approaches == (method,)
        ):
            return existing
        if existing.evidence["revision"] >= item.revision:
            raise ValueError("bank_revision_conflict")
    dossier = ProblemDossier.create_pending(
        dossier_id=key,
        scope="bank",
        owner_ward_id=None,
        stem=stem,
        tier="T2",
        solver_version="reviewed",
        now_at=now(),
    ).complete_solve(
        approaches=(method,),
        invariants=(),
        scoring_points=(),
        final_answers=item.final_answers,
        confidence="high",
        tier="T2",
        evidence=evidence,
    )
    return repo.save(dossier)
