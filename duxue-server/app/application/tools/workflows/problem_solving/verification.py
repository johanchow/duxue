"""Adult verification shared by the tool and worksheet services."""

from __future__ import annotations

import logging

from app.application.ports.problem_solving import QwenProblemSolverGateway
from app.application.services.workspace.guardian_mentor import _resolve_math_engine
from app.application.tools.workflows.problem_solving.pipeline import (
    solve_and_verify_problem,
)
from app.contexts.problem_solving.domain.dossier import ProblemProfile, StructuredStem
from app.contexts.problem_solving.domain.taxonomy import normalize_arithmetic_expression

logger = logging.getLogger(__name__)


def _has_reliable_baseline(result) -> bool:
    if not (result and result.final_answers):
        return False
    if result.status == "ready" and result.confidence == "high":
        return True
    if result.status not in {"ready", "low_confidence"}:
        return False
    evidence = result.evidence or {}
    completeness = evidence.get("subproblem_completeness")
    if isinstance(completeness, dict) and completeness.get("complete") is False:
        return False
    return (
        int(evidence.get("route_count") or 0) >= 2
        and evidence.get("comparison") == "consistent"
        and not evidence.get("stem_disputed")
        and evidence.get("anchor_verification") != "contradicted"
    )


def verify(stem, *, profile: ProblemProfile | None = None):
    engine = _resolve_math_engine()
    resolved_profile = profile or ProblemProfile.infer_from_text(stem, tier="T2")
    structured_stem = StructuredStem(
        subject=resolved_profile.subject,
        raw_text=stem,
        profile=resolved_profile,
    )
    result = solve_and_verify_problem(
        stem=structured_stem,
        solver=QwenProblemSolverGateway(),
        math_engine=engine,
        initial_tier="T2",
    )
    if _has_reliable_baseline(result):
        return dict(result.final_answers)
    # For an entire arithmetic expression, the isolated grammar can verify
    # the final answer directly even when route milestones lack anchors or
    # only one model route survives. The restricted arithmetic grammar must
    # independently prove equality; model agreement is not the proof here.
    if (
        result
        and len(result.final_answers) == 1
        and not (result.evidence or {}).get("stem_disputed")
    ):
        expression = normalize_arithmetic_expression(stem)
        answer = next(iter(result.final_answers.values()))
        if expression and engine.check_arithmetic([(expression, answer)], 3) == [
            "equal"
        ]:
            return dict(result.final_answers)
    evidence = (result.evidence or {}) if result else {}
    logger.warning(
        "problem.verify unverified status=%s confidence=%s route_count=%s comparison=%s",
        getattr(result, "status", None),
        getattr(result, "confidence", None),
        evidence.get("route_count"),
        evidence.get("comparison"),
    )
    return {}
