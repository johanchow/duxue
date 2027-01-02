"""Replay one decision point through the production path, K times.

The tutoring path is the production code: instruction builder, bounded model loop,
structure recovery, ``check_authority`` and the leak check (``tutor_loop``). Only the
database is replaced by the case's injected context.
"""

from __future__ import annotations

import base64
import copy
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace

from app.application.services.tutoring.teaching_skills import history_candidates
from app.application.services.tutoring.tutor_loop import judge_problem_summary, run_tutor_turn
from app.application.services.tutoring.tutor_tools import TutorToolbox
from app.application.services.tutoring.tutor_turn import build_tutor_instruction
from app.contexts.tutoring.domain.tutor_permit import (
    ProblemState,
    TutorPermit,
    TutorPermitPolicy,
)
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.ai.intent_classifier import ModelIntentClassifier
from evals.dataset import ASSETS_DIR
from evals.graders import failures, grade_result
from evals.grading import GradingResult, unavailable
from evals.outcome import Observation, classify
from evals.schema import EvalCase

_MIME = {".png": "image/png", ".webp": "image/webp"}


class ReviewCapture:
    def __init__(self, delegate):
        self.delegate = delegate
        self.last = None

    def leaks(self, **kwargs):
        self.last = None
        value = self.delegate.leaks(**kwargs)
        self.last = (
            copy.deepcopy(value)
            if isinstance(value, dict)
            else (
                {"leaks": value, "reason": "leak_detected" if value else "none"}
                if type(value) is bool
                else None
            )
        )
        return value

    def __getattr__(self, name):
        return getattr(self.delegate, name)


class RecordingToolbox(TutorToolbox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls = []

    def run(self, name, args):
        row = {
            "name": name,
            "args": copy.deepcopy(args) if isinstance(args, dict) else {},
            "result": None,
        }
        self.calls.append(row)
        try:
            value = super().run(name, args)
            row["result"] = copy.deepcopy(value)
            return value
        except Exception as error:
            row["error"] = type(error).__name__
            raise


class _NeverLeaks:
    """Used only when a caller supplies no judge (offline unit tests)."""

    def leaks(self, **_kwargs) -> bool:
        return False

    def visual_leaks(self, **_kwargs) -> bool:
        return False


@dataclass
class Backends:
    """What a run talks to. Live runs fill these with real components; tests with fakes."""

    tutor_model: object | None = None  # TutorModelPort
    backup_model: object | None = None  # TutorModelPort
    leak_judge: object | None = None  # LeakJudgePort
    intent_complete: Callable[..., str] | None = None
    image_target_selector: Callable | None = None
    semantic_grader: object | None = None
    math_engine: object | None = None
    ward_planner: Callable | None = None


@dataclass
class Sample:
    observation: Observation
    failures: list[str]
    latency_ms: float
    grading_result: GradingResult | None = None
    case_id: str | None = None
    check_id: str | None = None
    sample_index: int = 0
    evidence: dict = field(default_factory=dict)
    llm_calls: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            self.grading_result.status == "pass"
            if self.grading_result
            else not self.failures
        )


@dataclass
class CaseResult:
    case: EvalCase
    status: str = "ran"  # ran | skipped
    skip_reason: str | None = None
    samples: list[Sample] = field(default_factory=list)


def read_asset(path: Path) -> str:
    mime = _MIME.get(path.suffix.lower(), "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def missing_assets(case: EvalCase, assets_dir: Path) -> list[str]:
    return [name for name in case.asset_names if not (assets_dir / name).is_file()]


def build_input(
    case: EvalCase, assets_dir: Path
) -> tuple[list[dict], list[str | None]]:
    """The model-facing window rows (images as data URLs) and this turn's images."""
    window: list[dict] = []
    for row in case.history:
        view: dict = {"author": row.author, "text": row.text}
        if row.image_target_refs:
            view["image_target_refs"] = list(row.image_target_refs)
        if row.images:
            view["image_urls"] = [read_asset(assets_dir / name) for name in row.images]
        window.append(view)
    return window, [read_asset(assets_dir / name) for name in case.images]


def _observe_tutor(
    case: EvalCase,
    backends: Backends,
    window: list[dict],
    images: list,
    *,
    permit_override: TutorPermit | None = None,
) -> Observation:
    from app.agent_specs.image_refs import image_ref
    from app.application.services.tutoring.image_target import prepare_images

    original_pairs = [
        (asset, url)
        for row, view in zip(case.history, window)
        for asset, url in zip(row.images, view.get("image_urls", []))
    ]
    original_pairs.extend(zip(case.images, images))
    prepared = prepare_images(
        window,
        images,
        content=case.student_said,
        select=backends.image_target_selector,
        compare_previous=case.context.tutoring_intent == "compare_previous_image",
    )
    if prepared.target.ambiguous:
        return Observation(
            "clarify",
            act="clarify",
            reason="image_target_ambiguous",
            content="你想检查哪张图片？请说明图片编号。",
        )
    selected_assets = list(
        dict.fromkeys(
            asset
            for asset, url in original_pairs
            if url and image_ref(url) in prepared.refs
        )
    )
    window, images = prepared.window, prepared.images
    context = case.context
    if (
        backends.ward_planner is not None
        and len(images) == 1
        and images[0]
        and (permit_override is None or permit_override.answer_protected)
    ):
        from app.application.agent_entry.ward_turn import WardReadResults
        from app.application.gates.delivery import UNVERIFIED

        reads = WardReadResults()
        previous = {
            "window": [
                {"role": row["author"], "content": row["text"]}
                for row in window
                if row.get("text")
            ]
        }
        backends.ward_planner(
            owner="eval-ward",
            content=case.student_said,
            keys=list(case.images) if len(case.images) == 1 else ["page-0"],
            previous=previous,
            preloaded_images=images,
            reads=reads,
        )
        if reads.reviewed_page is not None:
            approved = not (reads.worksheet_counts is None and reads.reviewed_page == UNVERIFIED)
            return Observation(
                "hint_like" if approved else "fallback",
                act="guide",
                reason=None if approved else "worksheet_unverified",
                content=reads.reviewed_page,
                delivered_content=reads.reviewed_page,
                selected_images=selected_assets,
                selected_image_refs=prepared.refs,
                answer_protected=True,
                tool_calls=[
                    {
                        "name": "edu.worksheet_review",
                        "args": {},
                        "result": reads.worksheet,
                    }
                ],
            )
    problem = context.problem
    state = (
        ProblemState(
            status="open",
            active_subgoal=problem.active_subgoal,
            substantive_attempts=problem.substantive_attempts,
            hints_given=problem.hints_given,
            evidence_summary=problem.evidence_summary,
        )
        if problem
        else None
    )
    permit = (
        permit_override
        if permit_override is not None
        else TutorPermitPolicy.permit(state)
    )
    instruction = build_tutor_instruction(
        content=case.student_said,
        permit=permit,
        history_candidates=history_candidates(window),
        tutoring_intent=context.tutoring_intent,
    )
    from app.bootstrap.math_engine import math_engine

    tools = RecordingToolbox(
        None,
        math_engine=backends.math_engine if backends.math_engine is not None else math_engine(),
        tutoring_session_id=None,
        problem=SimpleNamespace(**problem.model_dump()) if problem else None,
        task_title=context.task_title,
        task_active=context.task_active,
        window=window,
    )
    review = ReviewCapture(backends.leak_judge or _NeverLeaks())
    envelope = (
        {"_dossier_gate": {"status": "pending", "confidence": "low", "allows_verdict_assertion": False}}
        if context.dossier_status == "pending" else {}
    )
    if context.grade_stage is not None:
        envelope["actor"] = {"role": "ward", "grade_stage": context.grade_stage}
    if context.thinking_effort is not None:
        envelope["_thinking_effort"] = context.thinking_effort
    result = run_tutor_turn(
        backends.tutor_model,
        envelope,
        instruction,
        window,
        images,
        tools,
        permit=permit,
        leak_judge=review,
        backup_model=backends.backup_model,
        task_title=context.task_title,
        problem_summary=judge_problem_summary(
            context.recent_problems
            or ([problem.summary] if problem and problem.summary else []),
            case.student_said,
            recent_utterances=window,
        ),
        # Keep offline replay on the same visual-review path as production. Inputs
        # originate only from the case's explicit current and history assets.
        judge_images=[
            image
            for image in [
                *(url for row in window for url in (row.get("image_urls") or [])),
                *images,
            ]
            if isinstance(image, str) and image
        ],
    )
    return replace(
        classify(result.call, result.vetting, leak_retried=result.leak_retried),
        selected_images=selected_assets,
        selected_image_refs=prepared.refs,
        tool_calls=tools.calls,
        exit_gate=review.last,
    )


def _observe_intent(
    case: EvalCase, backends: Backends, window: list[dict], images: list
) -> Observation:
    errors: list[str] = []

    def complete(**kwargs) -> str:
        try:
            return backends.intent_complete(**kwargs)
        except ModelGatewayError as error:
            errors.append(str(error))
            raise

    proposal = ModelIntentClassifier(complete=complete).propose(
        content=case.student_said,
        focus_agent_type=case.context.focus_agent_type,
        recent_utterances=window,
        current_images=images,
    )
    return Observation(proposal.intent, error=errors[0] if errors else None)


def _evidence(case, obs):
    return {
        "history": [r.model_dump(mode="json") for r in case.history],
        "student_said": case.student_said,
        "current_images": case.images,
        "input_snapshot": {
            "origin": case.snapshot_origin,
            "context": case.context.model_dump(mode="json"),
        },
        "response": {
            "message": obs.delivered_content
            if obs.delivered_content is not None
            else obs.content,
            "visual": obs.visual_payload,
            "lessons": obs.delivered_lessons,
        },
        "selected_images": obs.selected_images,
    }


def unrun_sample(case, reason, *, status="error", sample_index=0):
    scoring = unavailable(case.grading, reason, status=status)
    return Sample(
        Observation(None, error=reason),
        failures(scoring),
        0,
        scoring,
        case.case_id or case.id,
        case.check_id,
        sample_index,
    )


def run_sample(
    case: EvalCase,
    backends: Backends,
    window: list[dict],
    images: list,
    *,
    permit_override: TutorPermit | None = None,
    sample_index=0,
) -> Sample:
    if case.snapshot_origin == "missing":
        return unrun_sample(case, "missing_input_snapshot", sample_index=sample_index)
    from app.infrastructure.ai.components import capture_llm_calls

    start = time.perf_counter()
    with capture_llm_calls() as llm_calls:
        try:
            observation = (
                _observe_intent(case, backends, window, images)
                if case.component == "companion.intent"
                else _observe_tutor(
                    case, backends, window, images, permit_override=permit_override
                )
            )
        except Exception as exc:
            failed = unrun_sample(
                case, f"execution_error:{type(exc).__name__}", sample_index=sample_index
            )
            failed.llm_calls = list(llm_calls)
            return failed
    latency = round((time.perf_counter() - start) * 1000, 1)
    evidence = _evidence(case, observation)
    if permit_override is not None:
        evidence["input_snapshot"]["permit"] = asdict(permit_override)
    urls = [url for row in window for url in row.get("image_urls", [])] + list(images)
    pairs = list(
        zip([name for row in case.history for name in row.images] + case.images, urls)
    )
    judge = None
    meta = {"record_digest": case.record_digest}
    if backends.semantic_grader is not None:
        judge = lambda rule: backends.semantic_grader.grade(
            rule,
            evidence=evidence,
            image_pairs=pairs,
            reference=case.grading.reference_response,
            criteria=[
                {"id": item.id, "type": item.type, "rubric": item.instructions()}
                for item in case.grading.model_graded
            ],
        )
        meta.update(backends.semantic_grader.metadata())
    grading_start = time.perf_counter()
    if observation.error:
        scoring = unavailable(case.grading, observation.error, meta=meta)
    else:
        scoring = grade_result(
            case, observation, judge=judge, latency_ms=latency, meta=meta
        )
    scoring.meta["grading_latency_ms"] = round(
        (time.perf_counter() - grading_start) * 1000, 1
    )
    return Sample(
        observation,
        failures(scoring),
        latency,
        scoring,
        case.case_id or case.id,
        case.check_id,
        sample_index,
        evidence,
        list(llm_calls),
    )


def run_cases(
    cases: list[EvalCase],
    backends: dict[str, Backends],
    *,
    samples: int = 5,
    workers: int = 4,
    assets_dir: Path | None = None,
    on_sample: Callable[[EvalCase], None] | None = None,
) -> list[CaseResult]:
    """``backends`` is keyed by component id. A case with a missing image is skipped, never passed."""
    if samples < 1:
        raise ValueError("samples must be positive")
    assets_dir = assets_dir or ASSETS_DIR
    results = [CaseResult(case) for case in cases]
    jobs: list[tuple[CaseResult, list[dict], list, int]] = []
    for result in results:
        if result.case.snapshot_origin == "missing":
            result.status, result.skip_reason = "skipped", "missing_input_snapshot"
            result.samples = [
                unrun_sample(result.case, result.skip_reason, sample_index=i)
                for i in range(samples)
            ]
            continue
        missing = missing_assets(result.case, assets_dir)
        if missing:
            result.status, result.skip_reason = (
                "skipped",
                f"missing_asset:{','.join(missing)}",
            )
            result.samples = [
                unrun_sample(result.case, result.skip_reason, sample_index=i)
                for i in range(samples)
            ]
            continue
        if result.case.component not in backends:
            result.status, result.skip_reason = "skipped", "no_backend"
            result.samples = [
                unrun_sample(result.case, result.skip_reason, sample_index=i)
                for i in range(samples)
            ]
            continue
        window, images = build_input(result.case, assets_dir)
        jobs.extend((result, window, images, i) for i in range(samples))

    def work(job):
        result, window, images, index = job
        sample = run_sample(
            result.case,
            backends[result.case.component],
            window,
            images,
            sample_index=index,
        )
        if on_sample:
            on_sample(result.case)
        return result, sample

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for result, sample in pool.map(work, jobs):
            result.samples.append(sample)
    return results


def sample_json(sample):
    payload = asdict(sample.observation)
    payload.update(
        case_id=sample.case_id,
        check_id=sample.check_id,
        sample_index=sample.sample_index,
        passed=sample.passed,
        failures=sample.failures,
        latency_ms=sample.latency_ms,
        evidence=sample.evidence,
        llm_calls=list(getattr(sample, "llm_calls", []) or []),
        response={
            "message": sample.observation.delivered_content
            if sample.observation.delivered_content is not None
            else sample.observation.content,
            "visual": sample.observation.visual_payload,
            "lessons": sample.observation.delivered_lessons,
        },
    )
    if sample.grading_result:
        payload.update(sample.grading_result.model_dump(mode="json"))
    return payload
