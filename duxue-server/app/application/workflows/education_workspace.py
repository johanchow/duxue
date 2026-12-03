"""Adult teaching materials built from page-level evidence and independent problem solves."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from hashlib import sha256
from fastapi import HTTPException

from app.agent_specs.catalog import load_catalog
from app.agent_specs.contexts import build_context
from app.agent_specs.definitions import load_definitions
from app.agent_specs.education_workspace import SkillChoice, UNITS
from app.agent_specs.release_runtime import configured_call
from app.agent_specs.runtime import execute_workflow
from app.application.ports.problem_solving import QwenProblemSolverGateway
from app.application.workflows.guardian_experience import _image
from app.application.workflows.guardian_mentor import _resolve_math_engine
from app.application.commands.problem_solving import solve_and_verify_problem
from app.contexts.problem_solving.domain.dossier import StructuredStem
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.ai import components

logger = logging.getLogger(__name__)


def proposal(unit, payload, images=None):
    def invoke(state):
        spec = components.COMPONENTS.get(unit)
        try:
            raw = components.invoke_json_component(
                spec=spec, user=build_context(unit, payload=payload, images=images)
            )
        except ModelGatewayError as error:
            if str(error) != "invalid_model_candidate":
                raise
            corrected = {
                **payload,
                "required_output_fields": list(UNITS[unit].model_fields),
                "validation_error": "上一次结构错误。仅输出当前步骤要求的 JSON 字段。",
            }
            raw = components.invoke_json_component(
                spec=spec, user=build_context(unit, payload=corrected, images=images)
            )
        return UNITS[unit].model_validate(raw)

    name = unit.replace(".", "-")
    catalog = load_catalog()
    if name in catalog.specs:
        run = execute_workflow(
            catalog.spec(name), handlers={unit: invoke}, conditions={}
        )
        return UNITS[unit].model_validate(run["results"][name + ".run"].unwrap())
    return invoke({})


@dataclass(frozen=True)
class Document:
    kind: str
    title: str
    blocks: list[dict]
    source_images: tuple[str | None, ...] = ()
    # Application-owned evidence, independent of mutable delivery blocks.
    verified_items: tuple[str, ...] = ()
    delivery_note: str | None = None
    instruction: str = ""
    context: dict | None = None


def evidence_digest(block):
    return sha256(
        json.dumps(block, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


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


def verify(stem):
    engine = _resolve_math_engine()
    result = solve_and_verify_problem(
        stem=StructuredStem(subject="general", raw_text=stem),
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
        expression = stem.strip().removesuffix("=").strip()
        answer = next(iter(result.final_answers.values()))
        if engine.check_arithmetic([(expression, answer)], 3) == ["equal"]:
            return dict(result.final_answers)
    evidence = (result.evidence or {}) if result else {}
    logger.warning(
        "workspace.verify unverified stem=%r status=%s confidence=%s route_count=%s "
        "comparison=%s anchor=%s disputed=%s timed_out=%s answers=%s",
        stem[:80],
        getattr(result, "status", None),
        getattr(result, "confidence", None),
        evidence.get("route_count"),
        evidence.get("comparison"),
        evidence.get("anchor_verification"),
        evidence.get("stem_disputed"),
        evidence.get("timed_out_routes"),
        getattr(result, "final_answers", None),
    )
    return {}


def assess(item, *, request=None):
    reviewed = {**item, "status": "needs_manual_review", "needs_manual_review": True}
    if not item["legible"] or not item["stem"].strip():
        return {**reviewed, "explanation": "题面、图形或作答信息不足"}
    try:
        answers = verify(item["stem"])
        if not answers:
            return {**reviewed, "explanation": "独立求解未形成可靠基准"}
        if item["kind"] == "variant_question":
            return {
                **item,
                "reference_answers": answers,
                "status": "verified",
                "needs_manual_review": False,
            }
        compare_payload = {**item, "reference_answers": answers}
        if request:
            compare_payload["request"] = request
        comparison = proposal("edu.answer-compare", compare_payload)
        score_fields = {}
        if comparison.score_earned is not None:
            score_fields["score_earned"] = comparison.score_earned
        if comparison.score_possible is not None:
            score_fields["score_possible"] = comparison.score_possible
        return {
            **reviewed,
            "reference_answers": answers,
            "explanation": comparison.explanation,
            "status": comparison.verdict
            if comparison.verdict != "uncertain"
            else "needs_manual_review",
            "needs_manual_review": comparison.verdict == "uncertain",
            **score_fields,
        }
    except Exception:
        return {**reviewed, "explanation": "独立核验暂不可用"}


def verified_blocks(items, *, request=None):
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [
            pool.submit(copy_context().run, assess, item, request=request)
            for item in items
        ]
        blocks = [job.result() for job in jobs]
    return blocks, tuple(
        evidence_digest(block) for block in blocks if not block["needs_manual_review"]
    )


def summarize_document(doc: Document) -> dict:
    if doc.kind == "grading_report":
        items = [b for b in doc.blocks if b.get("kind") == "grading_item"]
        wrong = [b for b in items if b.get("status") in {"incorrect", "partial"}]
        partial = [b for b in items if b.get("status") == "partial"]
        review = [b for b in items if b.get("needs_manual_review")]
        correct = [b for b in items if b.get("status") == "correct"]
        return {
            "kind": "grading_report",
            "title": doc.title,
            "total_items": len(items),
            "correct_count": len(correct),
            "partial_count": len(partial),
            "wrong_count": len(wrong),
            "needs_manual_review_count": len(review),
            "items": [
                {
                    "label": b.get("label", ""),
                    "page": b.get("page"),
                    "status": b.get("status"),
                    **({"bbox": b["bbox"]} if b.get("bbox") else {}),
                    **({"mark_anchor": b["mark_anchor"]} if b.get("mark_anchor") else {}),
                    **(
                        {"score_earned": b["score_earned"]}
                        if b.get("score_earned") is not None
                        else {}
                    ),
                    **(
                        {"score_possible": b["score_possible"]}
                        if b.get("score_possible") is not None
                        else {}
                    ),
                    **(
                        {
                            "reference_answers": b.get("reference_answers") or {},
                            "explanation": str(b.get("explanation") or "")[:240],
                        }
                        if b.get("status") in {"incorrect", "partial"}
                        else {}
                    ),
                }
                for b in items[:30]
            ],
            "wrong_items": [
                {
                    "label": b.get("label", ""),
                    "page": b.get("page"),
                    "status": b.get("status"),
                    "stem": str(b.get("stem") or "")[:300],
                    "student_answer": str(b.get("student_answer") or "")[:120],
                    "reference_answers": b.get("reference_answers") or {},
                    "explanation": str(b.get("explanation") or "")[:240],
                    **(
                        {"score_earned": b["score_earned"]}
                        if b.get("score_earned") is not None
                        else {}
                    ),
                    **(
                        {"score_possible": b["score_possible"]}
                        if b.get("score_possible") is not None
                        else {}
                    ),
                }
                for b in wrong[:10]
            ],
            "review_items": [
                {
                    "label": b.get("label", ""),
                    "page": b.get("page"),
                    "explanation": str(b.get("explanation") or "")[:200],
                }
                for b in review[:5]
            ],
        }
    if doc.kind == "creative_work":
        diagrams = [b for b in doc.blocks if b.get("kind") == "diagram"]
        return {
            "kind": "creative_work",
            "title": doc.title,
            "block_count": len(doc.blocks),
            "diagram_count": len(diagrams),
        }
    variants = [b for b in doc.blocks if b.get("kind") == "variant_question"]
    verified = [b for b in variants if b.get("status") == "verified"]
    review = [b for b in variants if b.get("needs_manual_review")]
    return {
        "kind": doc.kind,
        "title": doc.title,
        "variant_count": len(variants),
        "verified_count": len(verified),
        "needs_manual_review_count": len(review),
    }


def delivery_summary(doc):
    counts = summarize_document(doc)
    reviewed = counts.get("needs_manual_review_count", 0)
    tail = f"，{reviewed} 题待人工复核" if reviewed else ""
    if doc.kind == "grading_report":
        partial_count = counts.get("partial_count", 0)
        partial_part = f"，{partial_count} 题部分正确" if partial_count else ""
        incorrect_only = counts["wrong_count"] - partial_count
        return (
            f"已批改 {counts['total_items']} 题：{counts['correct_count']} 题正确"
            f"{partial_part}，{incorrect_only} 题需订正{tail}。"
        )
    if doc.kind == "lesson_pack":
        return f"讲义包含 {counts['variant_count']} 道变式练习，{counts['verified_count']} 道已通过自验{tail}。"
    return f"已整理 {counts['block_count']} 个内容段落，可在资源中审阅。"


def planner_allowed_skills(units: dict | None = None) -> frozenset[str]:
    """Return adult skills supported by both code execution and active planner schema."""
    from app.agent_specs.education_workspace import ADULT_PLANNER_SKILLS

    allowed = set(ADULT_PLANNER_SKILLS)
    active_units = units if units is not None else load_definitions().units
    planner = active_units.get("edu.skill-planner")
    schema = getattr(planner, "output_schema", None) if planner is not None else None
    if isinstance(schema, dict):
        enum_values = (
            (schema.get("properties") or {}).get("skill") or {}
        ).get("enum")
        if isinstance(enum_values, list):
            allowed &= {value for value in enum_values if isinstance(value, str) and value != "general"}
    return frozenset(allowed)


@configured_call
def choose_skill(
    *,
    content,
    keys,
    previous,
    role,
    tool_results=None,
    completed_steps=None,
    remaining_skill_budget=None,
):
    from app.application.agent.role_policy import evaluate_role_policy
    from app.application.tools.core_tools import build_default_registries

    units = load_definitions().units
    if "edu.skill-planner" not in units:
        return SkillChoice(skill="edu.homework_tutoring")
    _, skills = build_default_registries()
    executable = planner_allowed_skills(units)
    catalog = [
        item
        for item in skills.visible_catalog(evaluate_role_policy(role=role))
        if item["id"] in executable
    ]
    general_tools: list[str] = []
    if len(tool_results or []) < 2:
        general_tools.append("web.search")
        if keys:
            general_tools.append("image.inspect_crop")
    payload = {
        "message": content,
        "page_count": len(keys),
        "previous": previous or {},
        "skills": catalog,
        "tool_results": tool_results or [],
        "general_tools": general_tools,
    }
    if completed_steps is not None:
        payload["completed_steps"] = completed_steps
    if remaining_skill_budget is not None:
        payload["remaining_skill_budget"] = remaining_skill_budget
    choice = proposal("edu.skill-planner", payload)
    if choice.action == "finish":
        return choice
    if choice.skill != "general" and choice.skill not in {
        item["id"] for item in catalog
    }:
        return SkillChoice(skill="general")
    return choice


@configured_call
def prepare(
    *,
    owner,
    content,
    keys,
    skill_hint=None,
    previous=None,
    source_images=None,
    thread_id=None,
    role="guardian",
):
    skill = (
        skill_hint
        or choose_skill(content=content, keys=keys, previous=previous, role=role).skill
    )
    if skill not in {"edu.lesson_pack", "edu.worksheet_grading", "edu.creative_studio"}:
        return None
    from app.application.agent.registry import ToolContext
    from app.application.agent.selected_skill import execute_selected_skill
    from app.application.commands.workspace_documents import honest

    kind = (
        "lesson_pack"
        if skill == "edu.lesson_pack"
        else "creative_work"
        if skill == "edu.creative_studio"
        else "grading_report"
    )
    if kind == "grading_report" and not keys:
        raise HTTPException(422, "请按顺序上传需要批改的作业页")
    return execute_selected_skill(
        role=role,
        owner=owner,
        thread_id=thread_id,
        message=content,
        attachments=keys,
        skill=skill,
        tool="artifact.create_or_revise",
        arguments={"artifact_type": kind},
        invoke=lambda: build_document(
            owner=owner,
            content=content,
            keys=keys,
            skill=skill,
            previous=previous,
            source_images=source_images,
            tool_context=ToolContext(actor_id=owner, actor_role=role, thread_id=thread_id),
        ),
        gates={
            "artifact.verification_honesty": lambda phase, candidate: (
                phase == "write" or honest(phase, candidate)
            ),
            "ward.anti_ghostwriting": lambda _phase, _candidate: role != "ward",
        },
        summarize=lambda document: document.title,
    )


def build_document(*, owner, content, keys, skill, previous, source_images=None, tool_context=None):
    from app.agent_specs.runtime import notify_node_started
    from app.application.tools.core_tools import build_default_registries

    _, skills = build_default_registries()
    request = {"request": content, "skill_instructions": skills.get(skill).instructions}
    images = (
        tuple(source_images)
        if source_images is not None
        else tuple(_image(owner, key) for key in keys)
    )
    if skill == "edu.creative_studio":
        notify_node_started("edu.creative-author")
        from app.application.workflows.creative_studio import build_creative_document

        if any(image is None for image in images):
            raise HTTPException(422, "创作所需的原图不可用，请重新上传")
        return build_creative_document(
            content=content, previous=previous or {}, images=images,
            owner=owner, tool_context=tool_context,
        )
    if skill == "edu.lesson_pack":
        notify_node_started("edu.lesson-author")
        lesson = proposal(
            "edu.lesson-author",
            {**request, "previous": previous or {}},
            [image for image in images if image],
        )
        variants = [
            {"kind": "variant_question", "label": str(i), "stem": stem, "legible": True}
            for i, stem in enumerate(lesson.variants, 1)
        ]
        notify_node_started("edu.verify-variants")
        blocks, evidence = verified_blocks(variants)
        return Document(
            "lesson_pack",
            lesson.title,
            [{"kind": "teaching_notes", "text": lesson.teaching_notes}, *blocks],
            images,
            evidence,
        )
    if not keys:
        raise HTTPException(422, "请按顺序上传需要批改的作业页")
    notify_node_started("edu.worksheet-page")
    items = []
    for page_no, image in enumerate(images, 1):
        try:
            page = (
                proposal("edu.worksheet-page", {**request, "page": page_no}, [image])
                if image
                else None
            )
        except ModelGatewayError:
            page = None
        if page:
            items.extend(
                {**q.model_dump(), "kind": "grading_item", "page": page_no}
                for q in page.questions
            )
        if not page or not page.complete or not page.questions:
            items.append(
                {
                    "kind": "grading_item",
                    "page": page_no,
                    "label": "未辨明部分",
                    "stem": "",
                    "legible": False,
                    "student_answer": "",
                }
            )
    notify_node_started("edu.verify-grading")
    blocks, evidence = verified_blocks(items, request=content)
    return Document("grading_report", "作业批改诊断", blocks, images, evidence)
