"""Shared solution routes, consensus checks and blueprint execution."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace

from app.application.ports.math_engine import MathEnginePort, MathInput, MathSymbol
from app.application.ports.problem_solving import (
    ProblemSolverModelPort,
)
from app.application.tools.workflows.problem_solving.blueprint_planner import (
    verify_milestone_anchor_detail,
)
from app.contexts.problem_solving.domain.dossier import (
    AnchorVerifyState,
    DifficultyTier,
    DossierConfidence,
    DossierConfidencePolicy,
    DossierStatus,
    ProblemDossier,
    RouteComparisonStatus,
    ScoringPoint,
    StructuredStem,
    VerificationRoutingPolicy,
    compare_critical_conditions,
)
from app.contexts.tutoring.domain.blueprint import (
    Approach,
    Milestone,
    ProblemInvariant,
)
from app.infrastructure.ai.client import remaining_model_time
from app.infrastructure.ai.errors import ModelGatewayError, ModelTimeBudgetExceeded
from app.infrastructure.ai.parallel_routes import collect_solve_routes

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _ParsedRoute:
    approaches: tuple[Approach, ...] = ()
    invariants: tuple[ProblemInvariant, ...] = ()
    scoring_points: tuple[ScoringPoint, ...] = ()
    final_answers: dict[str, str] = None  # type: ignore[assignment]
    uncertain: bool = True
    anchor_state: AnchorVerifyState = "unknown"
    contradictions: tuple[dict, ...] = ()
    unknown_reasons: tuple[str, ...] = ()
    invalid_requests: tuple[dict, ...] = ()
    repair: dict | None = None

    def feedback(self) -> dict | None:
        issues = {}
        if self.contradictions:
            issues["contradictions"] = list(self.contradictions)
        if self.invalid_requests:
            issues["invalid_requests"] = list(self.invalid_requests)
        return issues or None

    def __post_init__(self):
        if self.final_answers is None:
            object.__setattr__(self, "final_answers", {})


def _call_solve_route(
    solver: ProblemSolverModelPort,
    *,
    stem: StructuredStem,
    images: list[str],
    route_hint: str,
    feedback: dict | None = None,
) -> dict | None:
    """A retry consumes the original branch deadline and cannot change tier."""
    from app.agent_specs.solve_policy import current_policy
    from app.infrastructure.ai.client import model_time_budget, remaining_model_time

    policy = current_policy()
    if not policy:
        return _try_solve_route(solver, stem, images, route_hint, feedback)
    if route_hint == "T1_backup" and not policy.T1.allow_backup:
        return None
    tier = policy.T2 if route_hint.startswith("T2_") else policy.T1
    try:
        with model_time_budget(tier.route_seconds):
            result = _try_solve_route(solver, stem, images, route_hint, feedback)
            remaining_model_time()
            return result
    except ModelTimeBudgetExceeded:
        remaining_model_time()  # A caller's shorter deadline still propagates.
        return None


def _try_solve_route(solver, stem, images, route_hint, feedback):
    from app.infrastructure.ai.client import remaining_model_time

    for attempt in range(2):
        try:
            remaining_model_time()
            if feedback is not None:
                return solver.solve_route(
                    stem=stem, images=images, route_hint=route_hint, feedback=feedback
                )
            return solver.solve_route(stem=stem, images=images, route_hint=route_hint)
        except ModelTimeBudgetExceeded:
            raise
        except TimeoutError:
            if attempt == 0 and feedback is None:
                continue
            return None
    return None


def _distance_claim_check(engine, actual: str, expected: str, interval: str | None = None) -> str:
    # Bind formula identifiers explicitly. The compute protocol uses names without underscores.
    identifiers = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
    names = dict.fromkeys(identifiers.findall(expected) + identifiers.findall(actual))
    if len(names) > 8:
        return "unknown"
    names = {name: f"d{i}" for i, name in enumerate(names)}
    normalized = [
        identifiers.sub(lambda match: names[match.group()], expr) for expr in (actual, expected)
    ]
    request = MathInput(
        op="equivalent", args={"left": normalized[0], "right": normalized[1]},
        symbols=[MathSymbol(name=name, domain="real") for name in names.values()],
        assumptions=[f"{names[interval]}:positive"] if interval else [],
    )
    status = verify_milestone_anchor_detail(engine, {
        "check_kind": "symbolic_equivalence",
        "canonical_target": normalized[1],
        "verify_request": request.model_dump(),
    })["status"]
    if status != "unknown" or not 1 <= len(names) <= 3:
        return status
    probe = MathInput(
        op="search_counterexample",
        args={
            "relation": f"({normalized[0]}) == ({normalized[1]})",
            "bounds": {name: [1, 4] for name in names.values()},
        },
        symbols=request.symbols,
        assumptions=request.assumptions,
    )
    return verify_milestone_anchor_detail(engine, {
        "check_kind": "solution_set_or_counterexample",
        "canonical_target": normalized[1],
        "verify_request": probe.model_dump(),
    })["status"]


def _parse_and_verify_route(
    engine: MathEnginePort | None, raw: dict | None, distance_evidence: dict | None = None,
) -> _ParsedRoute:
    if not isinstance(raw, dict):
        return _ParsedRoute()
    approaches: list[Approach] = []
    contradictions: list[dict] = []
    invalid_requests: list[dict] = []
    unknown_reasons: list[str] = []
    for raw_app in (raw.get("approaches") or [])[:3]:
        if not isinstance(raw_app, dict) or not raw_app.get("id") or not raw_app.get("name"):
            continue
        milestones: list[Milestone] = []
        for raw_ms in (raw_app.get("milestones") or [])[:8]:
            if not isinstance(raw_ms, dict) or not raw_ms.get("id") or not raw_ms.get("goal"):
                continue
            detail = verify_milestone_anchor_detail(engine, raw_ms)
            v_status = detail["status"]
            if v_status == "unknown":
                unknown_reasons.append(detail["reason"] or "unknown")
            if v_status == "contradicted" or detail.get("invalid_fields"):
                issue = {
                    "approach_id": str(raw_app["id"])[:32],
                    "milestone_id": str(raw_ms["id"])[:32],
                    "check_kind": str(raw_ms.get("check_kind"))[:64],
                    "goal": str(raw_ms["goal"])[:200],
                    "canonical_target": str(raw_ms.get("canonical_target") or "")[:500],
                    "reason": detail["reason"],
                }
                if v_status == "contradicted":
                    contradictions.append({**issue, "engine_result": detail["engine_result"]})
                else:
                    request = raw_ms.get("verify_request")
                    invalid_requests.append({
                        **issue, "fields": detail["invalid_fields"],
                        "op": str(request.get("op") or "")[:64] if isinstance(request, dict) else None,
                    })
            milestones.append(
                Milestone.from_dict({**raw_ms, "verification_status": v_status})
            )
        if milestones:
            approaches.append(
                Approach(
                    id=str(raw_app["id"])[:32],
                    name=str(raw_app["name"])[:120],
                    milestones=tuple(milestones),
                )
            )
    invariants = tuple(
        ProblemInvariant.from_dict(c)
        for c in (raw.get("implicit_constraints") or [])[:8]
        if isinstance(c, dict) and c.get("id") and c.get("expression")
    )
    scoring = tuple(
        ScoringPoint.from_dict(sp)
        for sp in (raw.get("scoring_points") or [])[:10]
        if isinstance(sp, dict) and sp.get("id") and sp.get("step")
    )
    raw_finals = raw.get("final_answers")
    finals: dict[str, str] = {}
    if isinstance(raw_finals, dict):
        for k, v in list(raw_finals.items())[:10]:
            if isinstance(v, (str, int, float)) and str(v).strip():
                finals[str(k)[:32]] = str(v).strip()[:500]
    uncertain = bool(raw.get("uncertain", False)) or bool(
        distance_evidence and (distance_evidence["status"] != "read" or distance_evidence.get("unresolved_parts"))
    )
    apps_tuple = tuple(approaches)
    anchor_state = DossierConfidencePolicy.classify_anchor_verification(apps_tuple)
    if distance_evidence and distance_evidence["status"] == "read":
        claims = raw.get("distance_claims")
        missing = False
        for formula in distance_evidence["formulas"]:
            values = claims.get(formula["slot"]) if isinstance(claims, dict) else None
            for key, expected in formula["expected"].items():
                actual = values.get(key) if isinstance(values, dict) else None
                if not engine or not isinstance(actual, str) or not 0 < len(actual) <= 160:
                    missing = True
                    continue
                status = _distance_claim_check(engine, actual, expected, formula.get("interval_symbol"))
                if status == "contradicted":
                    contradictions.append({
                        "part": formula["part"],
                        "reason": "distance_endpoint_mismatch",
                        "canonical_target": expected,
                        "engine_result": actual,
                    })
                elif status != "verified":
                    missing = True
        if contradictions:
            anchor_state = "contradicted"
        elif missing:
            anchor_state = "unknown"
        uncertain |= bool(contradictions) or missing
    return _ParsedRoute(
        approaches=apps_tuple,
        invariants=invariants,
        scoring_points=scoring,
        final_answers=finals,
        uncertain=uncertain,
        anchor_state=anchor_state,
        contradictions=tuple(contradictions),
        unknown_reasons=tuple(dict.fromkeys(unknown_reasons)),
        invalid_requests=tuple(invalid_requests),
    )


def _semantic_compare_answers(
    stem: StructuredStem,
    ans_a: dict[str, str],
    ans_b: dict[str, str],
) -> RouteComparisonStatus:
    """Subject-agnostic semantic equivalence fallback when deterministic comparison is incomparable.

    Reuses the lightweight non-thinking `edu.answer-compare` model slot so it works across
    all K12 subjects (units, multi-value answers, conceptual explanations) without requiring
    a new admin release slot. Safely degrades to `incomparable` if unavailable.
    """
    try:
        from app.infrastructure.ai import components
        from app.infrastructure.ai.client import remaining_model_time

        remaining = remaining_model_time()
        if remaining is not None and remaining < 2.0:
            return "incomparable"
        spec = components.COMPONENTS.get("edu.answer-compare")
        if spec is None:
            return "incomparable"
        payload = {
            "task": "route_semantic_agreement",
            "subject": stem.subject,
            "stem": stem.raw_text[:2000],
            "route_a_answers": ans_a,
            "route_b_answers": ans_b,
            "instruction": (
                "独立判断两路求解的最终结论在当前学科下是否实质等价（忽略标点、排版、单位写法差异）。"
                "重点比对核心客观结论（数值、表达式、选项、正误判断、核心观点）是否一致且无矛盾："
                "若一方仅给出核心结论、另一方在 final_answers 中附带了估算/推导/解释过程，只要核心结论一致且无矛盾，应判为等价（verdict=correct）；"
                "仅当存在实质数值/方向/事实/判断矛盾时填 incorrect；仅当独立小问结论缺失或信息不足无法判断核心结论是否一致时填 uncertain。"
            ),
        }
        import json

        raw = components.invoke_json_component(
            spec=spec,
            user=json.dumps(payload, ensure_ascii=False),
        )
        verdict = str((raw or {}).get("verdict") or "").strip().lower()
        if verdict == "correct":
            return "consistent"
        if verdict == "incorrect":
            return "contradicted"
        return "incomparable"
    except Exception:  # noqa: BLE001
        return "incomparable"


def _compare_answers(
    engine: MathEnginePort | None,
    ans_a: dict[str, str],
    ans_b: dict[str, str],
    *,
    stem: StructuredStem | None = None,
    semantic_comparator: Callable[
        [StructuredStem, dict[str, str], dict[str, str]], RouteComparisonStatus
    ]
    | None = None,
) -> RouteComparisonStatus:
    """Three-state route comparison: consistent | contradicted | incomparable.

    Deterministic string/math-engine comparison runs first (0ms). Only when that yields
    `incomparable` and the problem's unified routing policy allows semantic fallback
    (e.g. units, multi-value wording, non-math K12 subjects) does it invoke the lightweight
    semantic equivalence comparator.
    """
    if not ans_a or not ans_b:
        return "incomparable"

    def _try_semantic() -> RouteComparisonStatus:
        if stem is None:
            return "incomparable"
        mode = VerificationRoutingPolicy.decide_comparison_mode(stem.resolved_profile())
        if mode != "deterministic_then_semantic":
            return "incomparable"
        fn = semantic_comparator or _semantic_compare_answers
        return fn(stem, ans_a, ans_b)

    def _compare_pair(va: str, vb: str) -> str:
        if va.strip() == vb.strip():
            return "equal"
        if engine is None:
            return "incomparable"
        try:
            res = engine.execute(MathInput(op="equivalent", args={"left": va, "right": vb}))
            if res.status == "ok" and not res.conditions and res.verdict in {"equal", "not_equal"}:
                return res.verdict
        except Exception:  # noqa: BLE001 - unavailable engine cannot establish equivalence
            return "incomparable"
        return "incomparable"

    if set(ans_a) != set(ans_b):
        if len(ans_a) == len(ans_b) and all(
            _compare_pair(va, vb) == "equal"
            for va, vb in zip(ans_a.values(), ans_b.values())
        ):
            return "consistent"
        return _try_semantic()
    saw_incomparable = False
    for key, va in ans_a.items():
        verdict = _compare_pair(va, ans_b[key])
        if verdict == "equal":
            continue
        if verdict == "not_equal":
            return "contradicted"
        saw_incomparable = True
    if not saw_incomparable:
        return "consistent"
    return _try_semantic()


def _answers_agree(
    engine: MathEnginePort | None, ans_a: dict[str, str], ans_b: dict[str, str]
) -> bool:
    return _compare_answers(engine, ans_a, ans_b) == "consistent"


@dataclass(frozen=True)
class VerifiedSolution:
    """Stateless, persistence-free verified problem solution produced outside DB transactions.

    Shared by `ExecuteDossierSolveCommand` (which persists it onto a `ProblemDossier`
    aggregate root) and adult `Guardian` mentor explanations (zero student-domain writes).
    """

    stem: StructuredStem
    tier: DifficultyTier
    status: DossierStatus
    confidence: DossierConfidence
    approaches: tuple[Approach, ...] = ()
    invariants: tuple[ProblemInvariant, ...] = ()
    scoring_points: tuple[ScoringPoint, ...] = ()
    final_answers: dict[str, str] = None  # type: ignore[assignment]
    evidence: dict = None  # type: ignore[assignment]
    failure_reason: str | None = None

    def __post_init__(self):
        if self.final_answers is None:
            object.__setattr__(self, "final_answers", {})
        if self.evidence is None:
            object.__setattr__(self, "evidence", {})

    @classmethod
    def from_dossier(cls, dossier: ProblemDossier) -> VerifiedSolution:
        return cls(
            stem=dossier.stem,
            tier=dossier.tier,
            status=dossier.status,
            confidence=dossier.confidence,
            approaches=dossier.approaches,
            invariants=dossier.invariants,
            scoring_points=dossier.scoring_points,
            final_answers=dict(dossier.final_answers),
            evidence={k: v for k, v in dossier.evidence.items() if k != "reviewed_by"},
        )

    def mentor_projection(self) -> dict:
        return {
            "status": self.status,
            "confidence": self.confidence,
            "tier": self.tier,
            "stem": self.stem.to_dict(),
            "implicit_constraints": [inv.to_dict() for inv in self.invariants],
            "approaches": [app.to_dict() for app in self.approaches],
            "scoring_points": [sp.to_dict() for sp in self.scoring_points],
            "verified_final_answers": dict(self.final_answers)
            if self.status == "ready" and self.confidence == "high"
            else {},
            "candidate_final_answers": dict(self.final_answers)
            if self.confidence != "high"
            else {},
            "evidence": dict(self.evidence),
        }


def _reread_stem(solver, stem: StructuredStem, images, *, check_diagram=False) -> tuple[StructuredStem, bool]:
    """Attempt one independent read and stop if usable evidence is unavailable."""
    try:
        reread_raw = solver.extract_stem(text=stem.raw_text, images=images, independent_reread=True)
    except TimeoutError:
        remaining_model_time()  # Preserve the enclosing turn deadline if it expired.
        reread_raw = None
    if not isinstance(reread_raw, dict) or not str(reread_raw.get("raw_text") or "").strip():
        return replace(stem, needs_student_confirmation=True, reread_verified=False,
                       distance_evidence={**stem.distance_evidence, "reread_reason": "reread_unavailable"}
                       if stem.distance_evidence else None,
                       disputed_conditions=("reread_unavailable",)), True
    reread_stem = StructuredStem.from_dict(reread_raw)
    distance = stem.distance_evidence
    fresh_distance = reread_stem.distance_evidence
    if distance or fresh_distance:
        from app.contexts.problem_solving.domain.distance_evidence import (
            endpoint_readings,
            part_key,
        )

        if fresh_distance and fresh_distance["status"] == "read" and distance and distance["status"] == "read":
            before, after = endpoint_readings(distance), endpoint_readings(fresh_distance)
            conflicting = {part for part, kind in before.keys() & after.keys()
                           if before[(part, kind)] != after[(part, kind)]}
            if conflicting:
                unresolved = [
                    {"part": row["part"], "reason": "distance_endpoints_disputed"}
                    for row in fresh_distance["formulas"] if part_key(row["part"]) in conflicting
                ]
                return replace(stem, needs_student_confirmation=True, reread_verified=False,
                               distance_evidence={
                                   "status": "unclear", "reason": "distance_endpoints_disputed",
                                   "sources": fresh_distance["sources"], "unresolved_parts": unresolved,
                               },
                               disputed_conditions=("distance_endpoints_disputed",)), True
        if not fresh_distance or (fresh_distance["status"] != "read" and distance and distance["status"] == "read"):
            fresh_distance = distance
    agreed, disputed_reasons = compare_critical_conditions(stem, reread_stem)
    if check_diagram and (stem.diagram_summary != reread_stem.diagram_summary
                          or stem.subject != reread_stem.subject or reread_stem.disputed_conditions):
        agreed, disputed_reasons = False, ("diagram_unconfirmed",)
    if agreed:
        return replace(stem, reread_verified=True, needs_student_confirmation=False,
                       distance_evidence=fresh_distance), False
    return (
        replace(
            stem,
            reread_verified=False,
            needs_student_confirmation=True,
            disputed_conditions=disputed_reasons or (reread_stem.raw_text[:200],),
        ),
        True,
    )


def _repair_route(solver, stem, images, engine, hint, original):
    """One independent correction. Never clear a failed check by omitting it."""
    from app.agent_specs.solve_policy import current_policy
    from app.infrastructure.ai.client import can_start_repair

    feedback = original.feedback()
    if not feedback:
        return original

    reasons = list(dict.fromkeys(i["reason"] for group in feedback.values() for i in group))
    required = {
        (app.id, ms.id, ms.check_kind)
        for app in original.approaches for ms in app.milestones
        if ms.check_kind != "conceptual_rubric"
    }

    def record(outcome, route=original):
        return replace(route, repair={
            "initial": original.anchor_state,
            "reasons": reasons,
            "outcome": outcome,
        })

    policy = current_policy()
    if hint == "T1_backup" and policy and not policy.T1.allow_backup:
        return record("disabled")
    if not can_start_repair():
        return record("budget")
    feedback["required_anchors"] = [
        {"approach_id": app, "milestone_id": step, "check_kind": kind}
        for app, step, kind in sorted(required)
    ]
    try:
        raw = _call_solve_route(solver, stem=stem, images=images, route_hint=hint, feedback=feedback)
    except (ModelGatewayError, TimeoutError):
        return record("unavailable")
    if not raw:
        return record("unavailable")
    if not isinstance(raw, dict):
        return record("invalid_response")
    try:
        checked = _parse_and_verify_route(engine, raw, stem.distance_evidence)
    except (KeyError, TypeError, ValueError, AttributeError):
        # Malformed model data must not abort the other independent branch.
        return record("invalid_response")
    if checked.anchor_state != "verified" or checked.uncertain:
        return record("unresolved")
    verified = {
        (app.id, ms.id, ms.check_kind)
        for app in checked.approaches for ms in app.milestones
        if ms.verification_status == "verified"
    }
    if not required.issubset(verified):
        return record("missing_anchor")
    if not DossierConfidencePolicy.evaluate_subproblem_completeness(stem, checked.final_answers)["complete"]:
        return record("incomplete")
    return record("verified", checked)


def _solve_t2_branch(solver, stem, images, engine, hint):
    from app.agent_specs.solve_policy import current_policy
    from app.infrastructure.ai.client import model_time_budget

    policy = current_policy()
    # The initial attempt, engine and correction share the same branch deadline.
    with model_time_budget(policy.T2.route_seconds) if policy else nullcontext():
        raw = _call_solve_route(solver, stem=stem, images=images, route_hint=hint)
        original = _parse_and_verify_route(engine, raw, stem.distance_evidence)
        return _repair_route(solver, stem, images, engine, hint, original)


def _with_repairs(solution, routes):
    repairs = {hint: route.repair for hint, route in routes.items() if route.repair}
    if not repairs:
        return solution
    return replace(solution, evidence={**solution.evidence, "route_repairs": repairs})


def _finalize_backup(stem, primary, backup):
    effective = backup
    if (
        backup.repair
        and backup.repair["outcome"] in {"unavailable", "invalid_response"}
        and backup.anchor_state == "contradicted"
    ):
        # Backup returned no usable candidate after primary was deterministically falsified;
        # never emit the falsified primary's answers as surviving candidate answers.
        effective = _ParsedRoute(
            anchor_state=backup.anchor_state,
            contradictions=backup.contradictions,
            unknown_reasons=backup.unknown_reasons,
            repair=backup.repair,
        )
    result = _finalize_single_route(
        stem=stem, parsed=effective,
        used_backup=not backup.repair or backup.repair["outcome"] not in {"budget", "disabled"},
        prior_contradictions=primary.contradictions if primary else (),
    )
    return _with_repairs(result, {"T1_backup": backup})


def _finalize_single_route(
    *,
    stem: StructuredStem,
    parsed: _ParsedRoute,
    used_backup: bool = False,
    prior_contradictions: tuple[dict, ...] = (),
) -> VerifiedSolution:
    if not parsed.approaches:
        return VerifiedSolution(
            stem=stem,
            tier="T1",
            status="failed",
            confidence="low",
            evidence={
                "route_count": 1,
                "anchor_verification": parsed.anchor_state,
                "unknown_reasons": list(parsed.unknown_reasons),
                "used_backup": used_backup,
                "prior_contradictions": list(prior_contradictions),
            },
            failure_reason="no_valid_approaches_produced",
        )
    completeness = DossierConfidencePolicy.evaluate_subproblem_completeness(
        stem, parsed.final_answers
    )
    confidence = DossierConfidencePolicy.evaluate_confidence(
        bank_matched=False,
        route_count=1,
        comparison="consistent",
        approaches=parsed.approaches,
        stem_disputed=False,
        subproblems_complete=completeness["complete"],
    )
    if parsed.uncertain:
        confidence = "low"
    status: DossierStatus = (
        "ready" if confidence in {"high", "medium"} and parsed.approaches else "low_confidence"
    )
    return VerifiedSolution(
        stem=stem,
        tier="T1",
        status=status,
        confidence=confidence,
        approaches=parsed.approaches,
        invariants=parsed.invariants,
        scoring_points=parsed.scoring_points,
        final_answers=parsed.final_answers,
        evidence={
            "route_count": 1,
            "anchor_verification": parsed.anchor_state,
            "unknown_reasons": list(parsed.unknown_reasons),
            "all_anchors_verified": parsed.anchor_state == "verified",
            "subproblem_completeness": completeness,
            "used_backup": used_backup,
            "prior_contradictions": list(prior_contradictions),
            "contradictions": list(parsed.contradictions),
        },
    )


def _finalize_t2_routes(
    *,
    stem: StructuredStem,
    parsed_1: _ParsedRoute,
    parsed_2: _ParsedRoute,
    math_engine: MathEnginePort | None,
    stem_disputed: bool = False,
    precomputed_comparison: RouteComparisonStatus | None = None,
) -> VerifiedSolution:
    eliminated_route: str | None = None
    # Contradiction elimination: if one route is deterministically falsified and the other is not,
    # discard the falsified route and evaluate the surviving route independently.
    r1_bad = parsed_1.anchor_state == "contradicted"
    r2_bad = parsed_2.anchor_state == "contradicted"
    if r1_bad != r2_bad and (parsed_2 if r1_bad else parsed_1).approaches:
        eliminated_route = "T2_algebraic" if r1_bad else "T2_alternative"
        surviving = parsed_2 if r1_bad else parsed_1
        completeness = DossierConfidencePolicy.evaluate_subproblem_completeness(
            stem, surviving.final_answers
        )
        confidence = DossierConfidencePolicy.evaluate_confidence(
            bank_matched=False,
            route_count=1,
            comparison="incomparable",
            approaches=surviving.approaches,
            stem_disputed=stem_disputed,
            subproblems_complete=completeness["complete"],
        )
        if surviving.uncertain:
            confidence = "low"
        status: DossierStatus = "ready" if confidence in {"high", "medium"} else "low_confidence"
        return VerifiedSolution(
            stem=stem,
            tier="T2",
            status=status,
            confidence=confidence,
            approaches=surviving.approaches,
            invariants=surviving.invariants,
            scoring_points=surviving.scoring_points,
            final_answers=surviving.final_answers,
            evidence={
                "route_count": 1,
                "comparison": "incomparable",
                "routes_consistent": False,
                "eliminated_route": eliminated_route,
                "route_uncertain": surviving.uncertain,
                "anchor_verification": surviving.anchor_state,
                "unknown_reasons": list(surviving.unknown_reasons),
                "subproblem_completeness": completeness,
                "stem_disputed": stem_disputed,
            },
        )

    if r1_bad or r2_bad:
        precomputed_comparison = "incomparable"
    comparison = (
        precomputed_comparison
        if precomputed_comparison is not None
        else _compare_answers(math_engine, parsed_1.final_answers, parsed_2.final_answers, stem=stem)
    )
    merged_apps = list(parsed_1.approaches)
    if comparison == "consistent" and parsed_2.approaches:
        existing_ids = {a.id for a in merged_apps}
        for alt_app in parsed_2.approaches:
            alt_id = (
                alt_app.id
                if alt_app.id not in existing_ids
                else f"alt_{alt_app.id}"[:32]
            )
            merged_apps.append(replace(alt_app, id=alt_id))
    chosen_apps = tuple(merged_apps[:3]) or parsed_2.approaches
    # Never attach the other method’s assumptions to the selected solution.
    chosen_invs = parsed_1.invariants if parsed_1.approaches else parsed_2.invariants
    chosen_sps = parsed_1.scoring_points or parsed_2.scoring_points
    chosen_finals = parsed_1.final_answers if parsed_1.approaches else parsed_2.final_answers

    if not chosen_apps:
        return VerifiedSolution(
            stem=stem,
            tier="T2",
            status="failed",
            confidence="low",
            evidence={
                "route_count": 0,
                "comparison": comparison,
                "stem_disputed": stem_disputed,
            },
            failure_reason="no_valid_approaches_produced",
        )

    active_routes = int(bool(parsed_1.approaches)) + int(bool(parsed_2.approaches))
    completeness = DossierConfidencePolicy.evaluate_subproblem_completeness(
        stem, chosen_finals
    )
    confidence = DossierConfidencePolicy.evaluate_confidence(
        bank_matched=False,
        route_count=active_routes,
        comparison=comparison,
        approaches=tuple(merged_apps) or chosen_apps,
        stem_disputed=stem_disputed,
        subproblems_complete=completeness["complete"],
    )
    # The presentation cap of three methods must not hide unresolved evidence.
    route_checks = {
        hint: {
            "uncertain": route.uncertain,
            "anchor": route.anchor_state,
            "unknown_reasons": list(route.unknown_reasons),
            "complete": DossierConfidencePolicy.evaluate_subproblem_completeness(
                stem, route.final_answers
            )["complete"],
            "constraint_count": len(route.invariants),
        }
        for hint, route in (("T2_algebraic", parsed_1), ("T2_alternative", parsed_2))
        if route.approaches
    }
    if any(
        check["uncertain"] or not check["complete"] or check["anchor"] in {"unknown", "contradicted"}
        for check in route_checks.values()
    ):
        confidence = "low"
    status = (
        "ready"
        if confidence in {"high", "medium"} and chosen_apps
        else "low_confidence"
    )
    return VerifiedSolution(
        stem=stem,
        tier="T2",
        status=status,
        confidence=confidence,
        approaches=chosen_apps,
        invariants=chosen_invs,
        scoring_points=chosen_sps,
        final_answers=chosen_finals,
        evidence={
            "route_count": active_routes,
            "route_checks": route_checks,
            "comparison": comparison,
            "routes_consistent": comparison == "consistent",
            "eliminated_route": eliminated_route,
            "anchor_verification": DossierConfidencePolicy.classify_anchor_verification(tuple(merged_apps) or chosen_apps),
            "subproblem_completeness": completeness,
            "stem_disputed": stem_disputed,
        },
    )


def solve_and_verify_problem(
    *,
    stem: StructuredStem,
    images: list[str] | None = None,
    solver: ProblemSolverModelPort,
    math_engine: MathEnginePort | None = None,
    initial_tier: DifficultyTier = "T1",
    allow_t2_escalation: bool = True,
    question: str | None = None,
    bank_lookup=None,
) -> VerifiedSolution:
    """Pure out-of-transaction solving & deterministic verification pipeline.

    T1 and T2 are strictly separated (no T1 -> T2 escalation):
    - T1: single route + 4-state deterministic verification; if `contradicted`, optional on-demand
      reread for images (short-circuit on dispute) then heterogeneous backup solver.
    - T2: parallel independent routes + one evidence-driven repair per route + elimination +
      3-state comparison.
    """
    imgs = [img for img in (images or []) if isinstance(img, str) and img]
    tier: DifficultyTier = "T2" if initial_tier == "T2" else "T1"

    from app.agent_specs.blueprint_steps import EXTRACT
    from app.agent_specs.definitions import load_definitions

    if EXTRACT in load_definitions().units:
        return execute_blueprint(
            stem=stem,
            images=imgs,
            solver=solver,
            math_engine=math_engine,
            tier=tier,
            allow_upgrade=allow_t2_escalation,
            question=question, bank_lookup=bank_lookup,
        )

    # On-demand reread only when image stem was explicitly flagged unclear
    if imgs and stem.needs_student_confirmation and not stem.reread_verified:
        stem, disputed = _reread_stem(solver, stem, imgs)
        if disputed:
            return VerifiedSolution(
                stem=stem,
                tier=tier,
                status="low_confidence",
                confidence="low",
                evidence={"stem_disputed": True, "short_circuited": True},
            )

    if tier == "T1":
        raw_t1 = _call_solve_route(solver, stem=stem, images=imgs, route_hint="T1")
        if isinstance(raw_t1, dict) and raw_t1.get("subject"):
            stem = replace(stem, subject=str(raw_t1["subject"])[:32])
        parsed_t1 = _parse_and_verify_route(math_engine, raw_t1, stem.distance_evidence)
        has_t1_candidate = isinstance(raw_t1, dict) and bool(parsed_t1.approaches or parsed_t1.final_answers)
        if has_t1_candidate and not parsed_t1.feedback():
            return _finalize_single_route(stem=stem, parsed=parsed_t1, used_backup=False)
        # Contradicted on image problem -> on-demand reread first to check misread digits
        if parsed_t1.anchor_state == "contradicted" and imgs and not stem.reread_verified:
            stem, disputed = _reread_stem(solver, stem, imgs)
            if disputed:
                return VerifiedSolution(
                    stem=stem,
                    tier="T1",
                    status="low_confidence",
                    confidence="low",
                    evidence={
                        "stem_disputed": True,
                        "short_circuited": True,
                        "prior_contradictions": list(parsed_t1.contradictions),
                    },
                )
        if parsed_t1.feedback():
            parsed_backup = _repair_route(solver, stem, imgs, math_engine, "T1_backup", parsed_t1)
        else:
            raw_backup = _call_solve_route(solver, stem=stem, images=imgs, route_hint="T1_backup")
            parsed_backup = _parse_and_verify_route(math_engine, raw_backup, stem.distance_evidence)
        return _finalize_backup(stem, parsed_t1, parsed_backup)

    routes = collect_solve_routes(
        ("T2_algebraic", "T2_alternative"),
        lambda hint: _solve_t2_branch(solver, stem, imgs, math_engine, hint),
    )
    parsed_1 = routes.get("T2_algebraic", _ParsedRoute())
    parsed_2 = routes.get("T2_alternative", _ParsedRoute())
    result = _finalize_t2_routes(
        stem=stem,
        parsed_1=parsed_1,
        parsed_2=parsed_2,
        math_engine=math_engine,
        stem_disputed=False,
    )
    timeouts = [hint for hint in ("T2_algebraic", "T2_alternative") if hint not in routes]
    result = _with_repairs(result, routes)
    return replace(result, evidence={**result.evidence, "timed_out_routes": timeouts})



def execute_blueprint(
    *,
    stem,
    images,
    solver,
    math_engine,
    tier="T1",
    allow_upgrade=True,
    question=None,
    bank_lookup=None,
    workflow_spec=None,
    allow_language_direct=False,
):
    """Run the pinned topology; workers with a prepared stem resume at selection."""
    from app.agent_runtime.primitives import GateVerdict
    from app.agent_specs import blueprint_steps as steps
    from app.agent_specs.catalog import executing_node, load_catalog
    from app.agent_specs.runtime import execute_workflow

    _ = allow_upgrade  # Retained for backward-compatible signature; T1->T2 escalation removed.
    solution: VerifiedSolution | None = None
    disputed = False
    reread_origin: str | None = None
    image_bank_candidate = None
    route_outputs: dict[str, dict | None] = {}
    checked_branches: dict[str, _ParsedRoute] = {}
    parsed_t1: _ParsedRoute | None = None
    parsed_backup: _ParsedRoute | None = None
    parsed_t2: tuple[_ParsedRoute, _ParsedRoute] | None = None
    t2_comparison: RouteComparisonStatus | None = None

    spec = workflow_spec or load_catalog().spec(steps.WORKFLOW_ID)
    has_v2_start_edges = any(
        edge.source == "START" and edge.condition == "has_verified_stem" for edge in spec.edges
    )
    has_worksheet_edge = any(
        edge.source == steps.node_id("select") and edge.condition == "worksheet_batch"
        for edge in spec.edges
    )

    def extract(state):
        nonlocal stem, tier, solution
        raw = solver.extract_stem(
            text=question, images=images, independent_reread=False
        )
        if isinstance(raw, dict):
            if not images and question and question.strip():
                raw = {**raw, "raw_text": question.strip()}
            stem = StructuredStem.from_dict(raw)
            if images:
                from app.application.queries.subject_context import (
                    include_transcription,
                )
                include_transcription(stem.raw_text)
            tier = raw.get("tier") or "T1"
            if raw.get("is_worksheet_batch") or raw.get("worksheet_batch"):
                state["worksheet_batch"] = True
        else:
            tier = "T1"
        state["extracted_ok"] = isinstance(raw, dict)
        if allow_language_direct and isinstance(raw, dict) and raw.get("target_scope"):
            state["target_scope"] = raw["target_scope"]
        language_direct = (
            allow_language_direct and images and tier == "T1" and isinstance(raw, dict)
            and raw.get("guardian_task") == "english_writing" and stem.subject == "english"
            and raw.get("needs_student_confirmation") is False
            and bool(stem.raw_text.strip())
        )
        if language_direct:
            # A compact passage locator is not a bank fingerprint or verified answer.
            state["mentor_language"] = True
            solution = VerifiedSolution(stem=stem, tier="T1", status="low_confidence", confidence="low")
        return {
            "tier": tier, "extracted": isinstance(raw, dict),
            **({"distance_evidence": stem.distance_evidence} if stem.distance_evidence else {}),
        }

    def choose(state):
        nonlocal reread_origin, solution, image_bank_candidate
        if state.get("mentor_language"):
            branch = "mentor_language"
        elif state.get("worksheet_batch"):
            solution = VerifiedSolution(
                stem=stem,
                tier="T0",
                status="low_confidence",
                confidence="low",
                evidence={"skipped_reason": "worksheet_batch", "short_circuited": True},
            )
            branch = "worksheet_batch" if has_worksheet_edge else "complete"
        else:
            # Centralize T0 short-circuit and bank cache lookup in `select` so both
            # `START -> extract -> select` and `START -> select` (pre-extracted stem)
            # share identical gating behavior.
            if solution is None and tier == "T0" and not stem.needs_student_confirmation:
                solution = VerifiedSolution(
                    stem=stem, tier="T0", status="ready", confidence="medium"
                )
            if (
                solution is None
                and bank_lookup
                and not stem.needs_student_confirmation
                and (not images or (stem.diagram_summary and reread_origin is None))
            ):
                hit = bank_lookup(stem=stem)
                if hit and hit.scope == "bank" and hit.status == "ready" and hit.confidence == "high":
                    if images:
                        image_bank_candidate = hit
                    else:
                        solution = VerifiedSolution.from_dossier(hit)
            if image_bank_candidate and reread_origin == "bank" and not disputed:
                solution = VerifiedSolution.from_dossier(image_bank_candidate)

            if solution is not None:
                branch = "complete"
            elif image_bank_candidate:
                reread_origin = "bank"
                branch = "reread"
            elif images and stem.needs_student_confirmation and not stem.reread_verified:
                reread_origin = "select"
                branch = "reread"
            elif tier == "T2":
                branch = "complex"
            else:
                branch = "ordinary"
        state["branch"] = branch
        return GateVerdict(verdict="allow", reason_code=branch)

    def reread(state):
        nonlocal stem, disputed
        stem, disputed = _reread_stem(solver, stem, images, check_diagram=reread_origin == "bank")
        return {
            "verified": stem.reread_verified, "disputed": disputed,
            **({"distance_evidence": stem.distance_evidence} if stem.distance_evidence else {}),
        }

    def reread_check(state):
        nonlocal solution
        if disputed:
            solution = VerifiedSolution(
                stem=stem,
                tier="T2" if tier == "T2" else "T1",
                status="low_confidence",
                confidence="low",
                evidence={
                    "stem_disputed": True,
                    "short_circuited": True,
                    "reread_origin": reread_origin,
                },
            )
            branch = "disputed"
        elif reread_origin == "verify":
            branch = "backup"
        else:
            branch = "resume_select"
        state["branch"] = branch
        return GateVerdict(verdict="allow", reason_code=branch)

    def solve_parallel(hint):
        checked = _solve_t2_branch(solver, stem, images, math_engine, hint)
        checked_branches[hint] = checked
        return {"route_hint": hint, "anchor": checked.anchor_state, "repair": checked.repair}

    def solve_primary(state):
        node = executing_node.get()[1]
        hint = {
            steps.node_id("ordinary"): "T1",
            steps.node_id("primary"): "T2_algebraic",
        }[node]
        if hint.startswith("T2_"):
            return solve_parallel(hint)
        raw = _call_solve_route(solver, stem=stem, images=images, route_hint=hint)
        route_outputs[hint] = raw
        return {"route_hint": hint, "candidate": isinstance(raw, dict)}

    def solve_backup(state):
        nonlocal parsed_backup
        node = executing_node.get()[1]
        hint = {
            steps.node_id("backup"): "T1_backup",
            steps.node_id("alternative"): "T2_alternative",
        }[node]
        if hint.startswith("T2_"):
            return solve_parallel(hint)
        if parsed_t1 and parsed_t1.feedback():
            parsed_backup = _repair_route(solver, stem, images, math_engine, hint, parsed_t1)
            return {"route_hint": hint, "repair": parsed_backup.repair}
        raw = _call_solve_route(solver, stem=stem, images=images, route_hint=hint)
        route_outputs[hint] = raw
        return {"route_hint": hint, "candidate": isinstance(raw, dict)}

    def verify_t1(state):
        nonlocal stem, parsed_t1, reread_origin
        raw_t1 = route_outputs.get("T1")
        if isinstance(raw_t1, dict) and raw_t1.get("subject"):
            stem = replace(stem, subject=str(raw_t1["subject"])[:32])
        parsed_t1 = _parse_and_verify_route(math_engine, raw_t1, stem.distance_evidence)
        has_t1_candidate = isinstance(raw_t1, dict) and bool(parsed_t1.approaches or parsed_t1.final_answers)
        if not has_t1_candidate:
            branch = "backup"
        elif parsed_t1.anchor_state == "contradicted":
            if images and not stem.reread_verified and not any(
                issue["reason"] == "distance_endpoint_mismatch" for issue in parsed_t1.contradictions
            ):
                reread_origin = "verify"
                branch = "reread"
            else:
                branch = "backup"
        else:
            branch = "backup" if parsed_t1.invalid_requests else parsed_t1.anchor_state
        state["branch"] = branch
        return GateVerdict(verdict="allow", reason_code=branch)

    def verify_backup(state):
        nonlocal parsed_backup
        if parsed_backup is None:
            parsed_backup = _parse_and_verify_route(
                math_engine, route_outputs.get("T1_backup"), stem.distance_evidence,
            )
        return GateVerdict(verdict="allow", reason_code=parsed_backup.anchor_state)

    def verify_t2(state):
        nonlocal parsed_t2, t2_comparison
        def read_branch(key):
            # A late thread may finish after the fork deadline. Only accept joined branches.
            result = state["results"].get(steps.node_id(key))
            return checked_branches[result.data["route_hint"]] if result else _ParsedRoute()

        p1, p2 = read_branch("primary"), read_branch("alternative")
        parsed_t2 = (p1, p2)
        if "contradicted" in (p1.anchor_state, p2.anchor_state):
            t2_comparison = "incomparable"
        else:
            t2_comparison = _compare_answers(
                math_engine, p1.final_answers, p2.final_answers, stem=stem
            )
        return GateVerdict(verdict="allow", reason_code=t2_comparison)

    def finish(state):
        nonlocal solution
        if solution is None:
            if parsed_t2 is not None:
                solution = _finalize_t2_routes(
                    stem=stem,
                    parsed_1=parsed_t2[0],
                    parsed_2=parsed_t2[1],
                    math_engine=math_engine,
                    stem_disputed=disputed,
                    precomputed_comparison=t2_comparison,
                )
                solution = _with_repairs(solution, dict(zip(("T2_algebraic", "T2_alternative"), parsed_t2)))
                timeouts = [hint for key, hint in (("primary", "T2_algebraic"), ("alternative", "T2_alternative"))
                            if steps.node_id(key) not in state["results"]]
                solution = replace(solution, evidence={**solution.evidence, "timed_out_routes": timeouts})
            elif parsed_backup is not None:
                solution = _finalize_backup(stem, parsed_t1, parsed_backup)
            elif parsed_t1 is not None:
                solution = _finalize_single_route(
                    stem=stem,
                    parsed=parsed_t1,
                    used_backup=False,
                )
            else:
                solution = VerifiedSolution(
                    stem=stem,
                    tier="T2" if tier == "T2" else "T1",
                    status="failed",
                    confidence="low",
                    failure_reason="no_valid_approaches_produced",
                )
        if state.get("target_scope"):
            solution = replace(solution, evidence={**solution.evidence, "target_scope": state["target_scope"]})
        verified_assertions = [
            {"id": m.id, "canonical_target": m.canonical_target, "verification_status": m.verification_status}
            for a in solution.approaches
            for m in a.milestones
            if m.verification_status == "verified"
        ]
        target_subproblems = list(solution.stem.subproblems)
        if solution.evidence.get("short_circuited") and solution.status != "ready":
            coverage = "skipped"
        elif not target_subproblems:
            coverage = "complete" if solution.final_answers else "none"
        else:
            completeness = DossierConfidencePolicy.evaluate_subproblem_completeness(
                solution.stem, solution.final_answers
            )
            coverage = "complete" if completeness["complete"] else (
                "partial" if completeness["answered_count"] else "none"
            )
        solution = replace(
            solution,
            evidence={
                **solution.evidence,
                "stem_version": solution.stem.stem_version,
                "target_subproblems": target_subproblems,
                "verified_assertions": verified_assertions,
                "coverage": coverage,
            },
        )
        return {
            "tier": solution.tier,
            "status": solution.status,
            "confidence": solution.confidence,
            "stem_version": solution.stem.stem_version,
            "target_subproblems": target_subproblems,
            "verified_assertions": verified_assertions,
            "coverage": coverage,
        }

    start_branch = "has_verified_stem" if question is None else "needs_extract"
    conditions = {
        branch: (lambda state, expected=branch: state.get("branch") == expected)
        for branch in steps.CONDITIONS
    }
    conditions["needs_extract"] = lambda state: state.get("start_branch") == "needs_extract"
    conditions["has_verified_stem"] = lambda state: state.get("start_branch") == "has_verified_stem"

    execute_workflow(
        spec,
        handlers={
            steps.EXTRACT: extract,
            steps.ROUTE: choose,
            steps.REREAD: reread,
            steps.REREAD_CHECK: reread_check,
            steps.PLANNER_ID: solve_primary,
            steps.BACKUP: solve_backup,
            steps.VERIFY: verify_t1,
            steps.VERIFY_BACKUP: verify_backup,
            steps.VERIFY_T2: verify_t2,
            steps.FINISH: finish,
        },
        conditions=conditions,
        initial_state={"start_branch": start_branch},
        entry_node=None if has_v2_start_edges else (steps.node_id("select") if question is None else None),
        parallel_runner=collect_solve_routes,
    )
    return solution
