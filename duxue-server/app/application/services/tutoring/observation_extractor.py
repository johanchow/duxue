"""Upstream Tutoring -> Memory v3.1 EvidenceObservation extractor.

Enforces hard code-level educational redlines before emitting LearningFactRecorded.v1:
  1. AI-revealed answers never count as independent or guided mastery (`unobserved`).
  2. Hints or prior assistant guidance cap independence at `guided` (never `independent`).
  3. Problems with zero substantive student attempts emit zero observations.
  4. Every emitted `objective_id` must exist in the Curriculum knowledge graph (`level='objective'`).
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Literal

from sqlalchemy.orm import Session

from app.application.commands.memory_v3 import ObservationInput
from app.application.queries.curriculum import CurriculumQueryService
from app.infrastructure.messaging.outbox import publish_learning_fact
from app.infrastructure.persistence.models import (
    TutoringMessage,
    TutoringProblem,
    TutoringSession,
)

IndependenceType = Literal["independent", "guided", "unobserved"]
OutcomeType = Literal["correct", "incorrect", "partial"]

# Optional pluggable semantic extractor signature:
# (problem, messages, curriculum_service) -> list[dict[str, Any]]
SemanticExtractorFn = Callable[
    [TutoringProblem, list[TutoringMessage], CurriculumQueryService],
    list[dict[str, Any]],
]


def derive_independence(
    *,
    hints_given: int,
    has_prior_guide: bool,
    ai_revealed_answer: bool = False,
    proposed_independence: str | None = None,
) -> IndependenceType:
    """Code-enforced independence ceiling; models can never inflate guided/revealed work to independent."""
    if ai_revealed_answer:
        return "unobserved"
    if proposed_independence == "unobserved":
        return "unobserved"
    if hints_given > 0 or has_prior_guide:
        return "guided"
    if proposed_independence == "guided":
        return "guided"
    return "independent"


def resolve_curriculum_objective_ids(
    db: Session,
    *,
    candidate_ids: list[str] | None = None,
    topic_hints: list[str] | None = None,
    subject: str | None = None,
) -> list[str]:
    """Validate candidate LO IDs against CurriculumQueryService; drop any hallucinated keys."""
    cur = CurriculumQueryService(db)
    resolved: list[str] = []
    seen: set[str] = set()

    for raw_id in candidate_ids or []:
        key = str(raw_id or "").strip()
        if not key or key in seen:
            continue
        node = cur.get_node(key)
        if node is not None and node.level == "objective":
            seen.add(key)
            resolved.append(node.node_key)
        elif node is not None and node.level == "concept":
            for obj in cur.list_objectives_by_concept(node.node_key):
                if obj.node_key not in seen:
                    seen.add(obj.node_key)
                    resolved.append(obj.node_key)

    if resolved:
        return resolved

    for hint in topic_hints or []:
        text = str(hint or "").strip()
        if not text:
            continue
        matches = cur.resolve_topic_aliases(text, subject=subject)
        for m in matches:
            if m.level == "objective" and m.node_key not in seen:
                seen.add(m.node_key)
                resolved.append(m.node_key)
            elif m.level == "concept":
                for obj in cur.list_objectives_by_concept(m.node_key):
                    if obj.node_key not in seen:
                        seen.add(obj.node_key)
                        resolved.append(obj.node_key)
    return resolved


def _map_assessment_status_to_outcome(status: str | None) -> OutcomeType | None:
    if status in {"demonstrated", "resolved", "correct", "verified", "passed"}:
        return "correct"
    if status in {"incorrect", "misconception", "stuck", "rejected", "failed"}:
        return "incorrect"
    if status in {"partial", "progressing"}:
        return "partial"
    return None


def _has_prior_guide(messages: list[TutoringMessage], *, before_ts=None) -> bool:
    for m in messages:
        if m.role == "assistant" and not m.safety_blocked and m.evidence_kind == "guide":
            if before_ts is None or m.created_at < before_ts:
                return True
    return False


def _extract_blueprint_candidates(problem: TutoringProblem) -> tuple[list[str], list[str], str | None]:
    bp = problem.internal_blueprint if isinstance(problem.internal_blueprint, dict) else {}
    candidate_ids: list[str] = []
    for field in ("objective_ids", "learning_objectives", "curriculum_node_keys"):
        vals = bp.get(field)
        if isinstance(vals, list):
            candidate_ids.extend(str(v) for v in vals if v)
    topic_hints: list[str] = []
    for field in ("topic", "concept", "knowledge_point"):
        val = bp.get(field)
        if isinstance(val, str) and val.strip():
            topic_hints.append(val.strip())
    if problem.summary and problem.summary.strip():
        topic_hints.append(problem.summary.strip())
    subject = bp.get("subject") if isinstance(bp.get("subject"), str) else None
    return candidate_ids, topic_hints, subject


def extract_problem_observations(
    db: Session,
    *,
    problem: TutoringProblem,
    messages: list[TutoringMessage],
    extractor_fn: SemanticExtractorFn | None = None,
) -> list[dict[str, Any]]:
    """Extract grounded, policy-checked ObservationInput dicts for a single TutoringProblem."""
    if (problem.substantive_attempts or 0) <= 0:
        return []

    cur = CurriculumQueryService(db)
    hints_given = int(problem.hints_given or 0)
    bp_candidates, topic_hints, subject = _extract_blueprint_candidates(problem)
    ai_revealed = bool(
        isinstance(problem.internal_blueprint, dict)
        and problem.internal_blueprint.get("answer_revealed")
    )

    raw_items: list[dict[str, Any]] = []
    if extractor_fn is not None:
        raw_items = list(extractor_fn(problem, messages, cur) or [])
    else:
        # Derive deterministically from verified tutoring_assessment progress on ward attempts
        attempt_msgs = [
            m
            for m in messages
            if m.role == "ward"
            and isinstance(m.assessment_context, dict)
            and isinstance(m.assessment_context.get("progress"), dict)
        ]
        if attempt_msgs:
            lo_ids = resolve_curriculum_objective_ids(
                db, candidate_ids=bp_candidates, topic_hints=topic_hints, subject=subject
            )
            for idx, msg in enumerate(attempt_msgs, start=1):
                prog = msg.assessment_context["progress"]
                outcome = _map_assessment_status_to_outcome(prog.get("status"))
                if outcome is None:
                    continue
                prior_guide = _has_prior_guide(messages, before_ts=msg.created_at)
                proposed_ind = prog.get("independence")
                understanding = prog.get("understanding") or {}
                misconception = (
                    str(understanding.get("remaining_gap")).strip()[:120]
                    if isinstance(understanding, dict) and understanding.get("remaining_gap")
                    else None
                )
                for lo_id in lo_ids[:3]:
                    raw_items.append(
                        {
                            "objective_id": lo_id,
                            "step_ref": f"attempt_{idx}",
                            "dimension": "independence",
                            "independence": derive_independence(
                                hints_given=hints_given,
                                has_prior_guide=prior_guide,
                                ai_revealed_answer=ai_revealed,
                                proposed_independence=proposed_ind,
                            ),
                            "outcome": outcome,
                            "misconception_code": misconception if outcome != "correct" else None,
                        }
                    )

    # Final code-enforced validation gate over all items (whether deterministic or from extractor_fn)
    prior_guide_any = _has_prior_guide(messages)
    validated: list[dict[str, Any]] = []
    for item in raw_items:
        lo_ids = resolve_curriculum_objective_ids(
            db, candidate_ids=[str(item.get("objective_id") or "")], subject=subject
        )
        if not lo_ids:
            continue
        outcome = item.get("outcome")
        if outcome not in {"correct", "incorrect", "partial"}:
            continue
        enforced_ind = derive_independence(
            hints_given=hints_given,
            has_prior_guide=prior_guide_any,
            ai_revealed_answer=ai_revealed or bool(item.get("ai_revealed_answer")),
            proposed_independence=item.get("independence"),
        )
        obs = ObservationInput(
            objective_id=lo_ids[0],
            step_ref=str(item.get("step_ref") or "main")[:64],
            dimension=item.get("dimension") or "independence",
            independence=enforced_ind,
            outcome=outcome,
            misconception_code=item.get("misconception_code"),
            curriculum_version=item.get("curriculum_version"),
        )
        validated.append(obs.model_dump(exclude_none=True))
    return validated


def publish_problem_settlement_observations(
    db: Session,
    *,
    ward_id: str,
    tutor: TutoringSession,
    extractor_fn: SemanticExtractorFn | None = None,
) -> int:
    """Emit LearningFactRecorded.v1 with grounded LO observations for settled problems in a TutoringSession."""
    problems = (
        db.query(TutoringProblem)
        .filter_by(tutoring_session_id=tutor.id)
        .order_by(TutoringProblem.created_at)
        .all()
    )
    published = 0
    for prob in problems:
        msgs = (
            db.query(TutoringMessage)
            .filter_by(tutoring_session_id=tutor.id, problem_id=prob.id)
            .order_by(TutoringMessage.created_at, TutoringMessage.id)
            .all()
        )
        obs = extract_problem_observations(
            db, problem=prob, messages=msgs, extractor_fn=extractor_fn
        )
        if not obs:
            continue
        publish_learning_fact(
            db,
            ward_id=ward_id,
            event_type="tutoring.problem_settled",
            source_type="tutoring_problem",
            source_id=prob.id,
            source="system",
            visibility="guardian",
            scope={"domain": "academic", "channel": "independent_performance"},
            payload={
                "tutoring_session_id": tutor.id,
                "problem_id": prob.id,
                "observations": obs,
            },
        )
        published += 1
    return published


_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")


def make_llm_observation_extractor(
    *,
    model: str = "qwen3.8-flash",
    subject: str = "math",
    timeout: float = 25.0,
) -> SemanticExtractorFn:
    """Shared production & eval SemanticExtractorFn backed by the configured DashScope LLM.

    All outputs still pass through the deterministic code redlines in
    `extract_problem_observations()` (AI reveal -> unobserved, hints -> guided ceiling,
    Curriculum objective_id validation).
    """
    from app.infrastructure.ai.client import dashscope_client

    client = dashscope_client(timeout=timeout)

    def _extract(
        problem: TutoringProblem,
        messages: list[TutoringMessage],
        curriculum: CurriculumQueryService,
    ) -> list[dict[str, Any]]:
        slice_data = curriculum.get_curriculum_slice(subject=subject)
        catalog_lines = [f"- {n.node_key}: {n.title}" for n in slice_data.objectives]
        transcript_lines = [
            f"[{m.role} | kind={m.evidence_kind or 'msg'}] {m.content}"
            for m in messages
        ]
        prompt = (
            "你是教育测评专家。请根据以下学生与AI的答疑片段，提取学生在本题中体现出的学习目标观察（EvidenceObservation）。\n"
            "严格规则：\n"
            "1. 只能从给定的【可选学习目标目录】中选择 objective_id，严禁编造目录之外的 ID。\n"
            "2. 如果对话属于闲聊、情绪表达或与给定数学目录无关的科普探索，返回空数组 {\"observations\": []}。\n"
            "3. independence 只能取 \"independent\"（学生独立尝试，无前置引导）、\"guided\"（经AI提示引导后作答）或 \"unobserved\"（AI已直接给出答案，学生只是复述）。\n"
            "4. outcome 只能取 \"correct\"（正确）、\"incorrect\"（错误，含漏看定义域、符号错、公式错、部分关键步骤错）或 \"partial\"。\n"
            "5. 若同一步骤或同一题涉及多个学习目标或多阶段表现（如先独立失败、提示后做对），请分别输出多条观察，用不同 step_ref 区分。\n"
            "6. 只输出纯 JSON：{\"observations\": [{\"objective_id\": \"...\", \"step_ref\": \"step_1\", \"dimension\": \"independence\", \"independence\": \"...\", \"outcome\": \"...\", \"misconception_code\": null}]}\n\n"
            f"【题目摘要】\n{problem.summary or ''}\n\n"
            "【可选学习目标目录】\n" + "\n".join(catalog_lines) + "\n\n"
            "【对话记录】\n" + "\n".join(transcript_lines)
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=512,
            response_format={"type": "json_object"},
            extra_body={"enable_thinking": False},
        )
        raw = (resp.choices[0].message.content or "").strip()
        m = _JSON_BLOCK_RE.search(raw)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
        obs = data.get("observations")
        return obs if isinstance(obs, list) else []

    return _extract
