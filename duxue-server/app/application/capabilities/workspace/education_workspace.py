"""Adult teaching materials built from page-level evidence and independent problem solves."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Any
from fastapi import HTTPException

from app.infrastructure.ai.native_tools import ReadBatch, declarations
from app.agent_specs.catalog import load_catalog
from app.agent_specs.contexts import build_context
from app.agent_specs.definitions import load_definitions
from app.agent_specs.education_workspace import MainAgentStep, SkillChoice, UNITS
from app.agent_specs.release_runtime import configured_call
from app.agent_specs.runtime import run_operation
from app.application.ports.problem_solving import QwenProblemSolverGateway
from app.application.capabilities.workspace.guardian_experience import _image
from app.application.capabilities.workspace.guardian_mentor import _resolve_math_engine
from app.application.commands.problem_solving import solve_and_verify_problem
from app.contexts.problem_solving.domain.dossier import (
    ProblemProfile,
    StructuredStem,
    VerificationRoutingPolicy,
)
from app.contexts.problem_solving.domain.taxonomy import normalize_arithmetic_expression
from app.infrastructure.ai.errors import ModelGatewayError
from app.infrastructure.ai import components

logger = logging.getLogger(__name__)


def _run_talk_plan_search(search_args: dict[str, Any]) -> dict[str, Any]:
    from app.infrastructure.ai.learning_search import LearningSearch

    query = str(search_args.get("query") or "").strip()
    purpose = str(search_args.get("learning_purpose") or "live talk preparation").strip()
    if not query:
        return {"query": "", "status": "empty", "results": []}
    try:
        raw = LearningSearch().search(
            {"mode": "web", "query": query, "learning_purpose": purpose}
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("live_talk.web_search failed query=%r err=%s", query[:80], exc)
        return {"query": query, "status": "unavailable", "results": []}
    return {"query": query, "status": "ok", "data": raw}


class WorksheetSubmissionUnavailable(Exception):
    """The planner selected an authorized worksheet but supplied no evidence."""


def proposal(unit, payload, images=None):
    max_talk_searches = 2

    def invoke(state):
        spec = components.COMPONENTS.get(unit)
        turn_payload = dict(payload)
        if (unit == "edu.main-agent" and (payload.get("general_tools") or payload.get("worksheet_submission") or payload.get("worksheet_recall")) and payload.get("locked_skill") in (None, "edu.worksheet_review")
                and payload.get("remaining_skill_budget") != 0 and not payload.get("completed_steps")
                and spec.provider != "bedrock"):
            allowed = [t for t in payload.get("general_tools", [])
                       if not payload.get("locked_skill") or t != "web.search"]
            if "math.compute" not in allowed:
                allowed = [t for t in allowed if t == "web.search"]
            if payload.get("worksheet_recall"):
                allowed.append("recall_worksheet_review")
            native = declarations(allowed)
            if payload.get("worksheet_submission") and images:
                # Submitting evidence remains available after the final read batch.
                native += declarations(["math.compute"], worksheet=True, submission_only=True)
            spec = replace(spec, native_tools=native)
        if unit == "edu.talk-plan" and state is not None:
            prior_searches = state.get("search_results") or []
            if prior_searches:
                turn_payload["search_results"] = prior_searches
            turn_payload["remaining_search_budget"] = max(
                0, max_talk_searches - len(prior_searches)
            )
        try:
            raw = components.invoke_json_component(
                spec=spec, user=build_context(unit, payload=turn_payload, images=images)
            )
            if isinstance(raw, ReadBatch):
                return raw
            return UNITS[unit].model_validate(raw)
        except (ModelGatewayError, ValueError) as error:
            if isinstance(error, ModelGatewayError) and str(error) != "invalid_model_candidate":
                raise
            unit_def = load_definitions().units.get(unit)
            schema_props = (
                unit_def.output_schema.get("properties")
                if unit_def and isinstance(unit_def.output_schema, dict)
                else None
            )
            allowed_fields = (
                list(schema_props)
                if isinstance(schema_props, dict) and schema_props
                else list(UNITS[unit].model_fields)
            )
            corrected = {
                **turn_payload,
                "required_output_fields": allowed_fields,
                "validation_error": (
                    "上一次结构或字段不符合 Schema：仅允许输出顶层字段 "
                    f"{allowed_fields}；联网检索须嵌套在 search 字段内 "
                    '{"search":{"mode":"web","query":"...","learning_purpose":"..."}}，'
                    "勿把 mode/query 放顶层；就绪态须同时提供 goal、method、material、"
                    "language、role、preview、instructions、greeting（≤100字符）。"
                ),
            }
            raw = components.invoke_json_component(
                spec=spec, user=build_context(unit, payload=corrected, images=images)
            )
            return raw if isinstance(raw, ReadBatch) else UNITS[unit].model_validate(raw)

    if unit != "edu.talk-plan":
        return invoke({})

    state = {"search_results": []}
    while True:
        plan = run_operation("edu-talk-plan", "run", lambda: invoke(state), kind="agent")
        if not plan.search:
            return plan
        if len(state["search_results"]) >= max_talk_searches:
            return plan.model_copy(update={
                "search": None,
                "clarification": plan.clarification or "暂未查到足够可靠的参考原文或词表，你可以直接粘贴想考察的词句，或回复确认按常见内容自由练习。",
            })
        found = run_operation(
            "edu-talk-plan", "search",
            lambda: _run_talk_plan_search(plan.search.model_dump()),
        )
        state["search_results"].append(found)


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
    fragment_origins: dict | None = None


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
        if expression and engine.check_arithmetic([(expression, answer)], 3) == ["equal"]:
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
    profile = ProblemProfile.from_dict(item.get("profile")) or ProblemProfile.infer_from_text(
        item["stem"], tier="T2"
    )
    route = VerificationRoutingPolicy.decide_route(profile)
    if item["kind"] == "variant_question" and route == "skip_open":
        return {
            **item,
            "profile": profile.to_dict(),
            "status": "not_applicable",
            "needs_manual_review": False,
            "explanation": "开放活动/说理类题，无需数值自验",
        }
    try:
        try:
            answers = verify(item["stem"], profile=profile)
        except TypeError:
            answers = verify(item["stem"])
        if not answers:
            return {
                **reviewed,
                "profile": profile.to_dict(),
                "explanation": "独立求解未形成可靠基准",
            }
        if item["kind"] == "variant_question":
            return {
                **item,
                "profile": profile.to_dict(),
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
            "profile": profile.to_dict(),
            "reference_answers": answers,
            "explanation": comparison.explanation,
            "status": comparison.verdict
            if comparison.verdict != "uncertain"
            else "needs_manual_review",
            "needs_manual_review": comparison.verdict == "uncertain",
            **score_fields,
        }
    except Exception:
        return {**reviewed, "profile": profile.to_dict(), "explanation": "独立核验暂不可用"}


def verified_blocks(items, *, request=None):
    with ThreadPoolExecutor(max_workers=4) as pool:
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
                    "stem": str(b.get("stem") or "")[:300],
                    "student_answer": str(b.get("student_answer") or "")[:120],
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
    open_items = [b for b in variants if b.get("status") == "not_applicable"]
    review = [b for b in variants if b.get("needs_manual_review")]
    return {
        "kind": doc.kind,
        "title": doc.title,
        "variant_count": len(variants),
        "verified_count": len(verified),
        "open_activity_count": len(open_items),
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
    if (doc.context or {}).get("audio_delivery_failed"):
        from app.application.capabilities.creative.audio_tools import AUDIO_UNAVAILABLE

        return AUDIO_UNAVAILABLE
    if doc.kind == "creative_work" and any(
        b.get("kind") == "illustration" and b.get("prompt") and not b.get("asset_key")
        for b in (doc.blocks or ())
    ):
        return "参考内容已整理，插画正在后台生成，完成后会自动展示。"
    return f"已整理 {counts['block_count']} 个内容段落，可在资源中审阅。"


def _extract_skill_enum(schema: dict | None) -> list[str] | None:
    if not isinstance(schema, dict):
        return None
    skill_prop = (schema.get("properties") or {}).get("skill") or {}
    if isinstance(skill_prop.get("enum"), list):
        return [v for v in skill_prop["enum"] if isinstance(v, str)]
    for branch in skill_prop.get("anyOf") or ():
        if isinstance(branch, dict) and isinstance(branch.get("enum"), list):
            return [v for v in branch["enum"] if isinstance(v, str)]
    return None


def _load_turn_images(
    owner: str | None,
    keys: tuple[str, ...] | list[str] = (),
    *,
    limit: int = 8,
) -> list[str]:
    if not owner or not keys:
        return []
    loaded: list[str] = []
    for key in keys:
        if not isinstance(key, str) or not key:
            continue
        try:
            url = _image(owner, key)
        except Exception:  # noqa: BLE001 - unreadable attachment should not crash turn
            url = None
        if url:
            loaded.append(url)
            if len(loaded) >= limit:
                break
    return loaded


def planner_allowed_skills(units: dict | None = None) -> frozenset[str]:
    """Return adult skills supported by both code execution and active planner/main schema."""
    from app.agent_specs.education_workspace import ADULT_PLANNER_SKILLS

    allowed = set(ADULT_PLANNER_SKILLS)
    active_units = units if units is not None else load_definitions().units
    planner = active_units.get("edu.main-agent") or active_units.get("edu.skill-planner")
    schema = getattr(planner, "output_schema", None) if planner is not None else None
    enum_values = _extract_skill_enum(schema)
    if enum_values is not None:
        allowed &= {value for value in enum_values if value != "general"}
    return frozenset(allowed)


def executable_catalog(policy, allowed, *, registries=None):
    """Intersect active schema, role, installed command and entrypoint support."""
    from app.application.capabilities.shared_tools.core_tools import build_default_registries

    tools, skills = registries or build_default_registries()
    catalog = []
    for item in skills.visible_catalog(policy):
        skill_id = item["id"]
        if skill_id not in allowed:
            continue
        if policy.role == "ward" and skill_id == "edu.worksheet_review":
            if {"image.inspect_crop", "math.compute"} <= set(skills.get(skill_id).tools) & policy.base_tools:
                catalog.append(item)
            continue
        if policy.role == "ward" and skill_id == "edu.interactive_courseware":
            from app.agent_specs.mathstage import FLOW
            if FLOW not in load_catalog().specs or "edu.main-agent" not in load_definitions().units:
                continue
        if skill_id == "edu.homework_tutoring":
            catalog.append(item)
            continue
        command = ("courseware.create_or_revise" if skill_id == "edu.interactive_courseware"
                   else "artifact.create_or_revise")
        spec = tools.get_spec(command)
        if (spec and spec.access == "command" and policy.role in spec.allowed_roles
                and command in policy.all_permitted_tools and command in skills.get(skill_id).tools
                and tools.get_handler(spec.handler_id) is not None):
            catalog.append(item)
    return catalog


def has_main_agent() -> bool:
    try:
        return "edu.main-agent" in load_definitions().units
    except Exception:  # noqa: BLE001 - safe fallback when definitions not loaded
        return False


def has_general_agent() -> bool:
    try:
        return "edu.general-agent" in load_definitions().units
    except Exception:  # noqa: BLE001 - safe fallback when definitions not loaded
        return False


_ADMIN_TO_RUNTIME_READ_TOOL: dict[str, str] = {
    "tutoring.web_search": "web.search",
    "tutoring.inspect_image": "image.inspect_crop",
    "tutoring.math": "math.compute",
}


def general_tool_specs_for(
    role: str,
    *,
    keys: tuple[str, ...] | list[str] = (),
    configured_tools: list[str] | tuple[str, ...] | None = None,
    allow_tools: bool = True,
) -> tuple[list[str], list[dict[str, Any]]]:
    if not allow_tools:
        return [], []
    from app.application.agent_entry.role_policy import evaluate_role_policy
    from app.application.capabilities.shared_tools.core_tools import build_default_registries

    tools, _ = build_default_registries()
    policy = evaluate_role_policy(role=role)
    candidates = (
        list(configured_tools)
        if configured_tools is not None
        else ["web.search", "image.inspect_crop"]
    )
    general_tools: list[str] = []
    for raw_tid in candidates:
        tid = _ADMIN_TO_RUNTIME_READ_TOOL.get(raw_tid, raw_tid)
        if tid not in policy.base_tools or tid == "agent.load_skill":
            continue
        tool = tools.get_spec(tid)
        if (not tool or tool.access != "read" or policy.role not in tool.allowed_roles
                or tools.get_handler(tool.handler_id) is None):
            continue
        if tid == "image.inspect_crop" and not keys:
            continue
        if tid not in general_tools:
            general_tools.append(tid)
    general_tool_specs = [
        {
            "id": tid,
            "description": spec.description,
            **(
                {"modes": list(spec.input_schema["properties"]["mode"]["enum"])}
                if isinstance(spec.input_schema.get("properties", {}).get("mode"), dict)
                and "enum" in spec.input_schema["properties"]["mode"]
                else {}
            ),
        }
        for tid in general_tools
        if (spec := tools.get_spec(tid)) is not None
    ]
    return general_tools, general_tool_specs


@configured_call
def run_main_step(
    *,
    content: str,
    keys: tuple[str, ...] | list[str] = (),
    previous: dict | None = None,
    role: str = "guardian",
    owner: str | None = None,
    tool_results: list[dict] | None = None,
    completed_steps: list[dict] | None = None,
    remaining_skill_budget: int | None = None,
    locked_skill: str | None = None,
    preloaded_images: list[str] | None = None,
) -> MainAgentStep | ReadBatch:
    from app.application.agent_entry.role_policy import (
        evaluate_role_policy,
        normalize_role,
        resolve_effective_teaching_policy,
    )

    normalized_role = normalize_role(role)
    units = load_definitions().units
    unit = units["edu.main-agent"]
    catalog = executable_catalog(evaluate_role_policy(role=normalized_role), planner_allowed_skills(units))
    if locked_skill and locked_skill not in {item["id"] for item in catalog}:
        raise PermissionError("skill unavailable")
    general_tools, general_tool_specs = general_tool_specs_for(
        normalized_role,
        keys=keys,
        configured_tools=unit.tools,
        allow_tools=len(tool_results or []) < 2,
    )
    # Native arithmetic is only advertised in a tool-capable planner pass.
    if tool_results is None or locked_skill not in (None, "edu.worksheet_review"):
        general_tools = [tool for tool in general_tools if tool in {"web.search", "image.inspect_crop"}]
    general_tool_specs = [item for item in general_tool_specs if item["id"] in general_tools]
    payload: dict[str, Any] = {
        "actor_role": normalized_role,
        "message": content,
        "page_count": len(keys),
        "previous": previous or {},
        "skills": catalog,
        "tool_results": tool_results or [],
        "general_tools": general_tools,
        "general_tool_specs": general_tool_specs,
    }
    if normalized_role == "ward":
        # The shared output schema also serves adults. Make the student-only
        # requirements explicit on the model wire without changing adult calls.
        payload["ward_response_contract"] = {
            "required": ["teaching_policy", "action"],
            "properties": {
                "teaching_policy": {"enum": ["standard", "homework", "pronunciation"]},
                "action": {"enum": ["respond", "run_skill", "call_read_tool"]},
                "problem_complexity": {"enum": ["direct", "standard", "complex"]},
                "off_sprint_topic": {"type": "boolean"},
            },
            "required_for_single_problem": ["problem_complexity"],
            "required_with_sprint_topic": ["off_sprint_topic"],
        }
        payload["ward_policy_instruction"] = (
            "当前用户为学生（ward），必须填写 teaching_policy："
            "1) homework：学生要求核对已写答案的整页编号算术作业且提供 check_written_arithmetic 时，优先调用该函数提交原图转写，不输出正文或路由。"
            "整页混合或语言练习用 check_written_page，不重启单题流程。其他具体习题、作业或待交创作，求思路/求解/校验/答案/选项或继续推导，必须选 action=run_skill 且 skill=edu.homework_tutoring，严禁直接给答案；"
            "2) pronunciation：只想听单词或句子读法，选 action=run_skill 且 skill=edu.homework_tutoring；"
            "3) standard：脱离具体习题的独立科普、概念释义、闲聊或非作业自由创作（可 action=respond 直接回答，或从 skills 中选择可执行的能力。用户明确要求制作可操作的原理演示时选择 edu.interactive_courseware，仅询问概念时直接解释）。"
        )
    if completed_steps is not None:
        payload["completed_steps"] = completed_steps
    if remaining_skill_budget is not None:
        payload["remaining_skill_budget"] = remaining_skill_budget
    if normalized_role == "ward" and len(keys) == 1 and any(item["id"] == "edu.worksheet_review" for item in catalog):
        from app.application.capabilities.shared_tools.core_tools import build_default_registries
        _, skills = build_default_registries()
        payload["worksheet_guidance"] = skills.get("edu.worksheet_review").instructions
        if tool_results is not None and locked_skill in (None, "edu.worksheet_review"):
            authorized, _ = general_tool_specs_for(normalized_role, keys=keys, configured_tools=unit.tools)
            payload["worksheet_submission"] = {"math.compute","image.inspect_crop"}.issubset(authorized)
            if tool_results and payload["worksheet_submission"]:
                payload["worksheet_guidance"] += " 已提供局部读取结果。如为整页核对，现在直接提交核对函数，未辨明处标注待核验。"
    if (normalized_role == "ward" and not keys and not locked_skill and tool_results == []
            and any(item["id"] == "edu.worksheet_review" for item in catalog)
            and (previous or {}).get("window") and previous["window"][-1].get("worksheet_counts")):
        payload["worksheet_recall"] = True
        payload["ward_policy_instruction"] += " 若只追问上一页是否全部做对，必须调用 recall_worksheet_review 复述已核验数量。"
    if locked_skill:
        payload["locked_skill"] = locked_skill
        payload["handoff_instruction"] = (
            f"目标技能已由用户显式锁定为 {locked_skill}。请返回 action=run_skill、skill={locked_skill}；"
            "若当前输入包含指代（如“这个题”“刚才那页”“上面第2问”）或信息不完整，必须结合 previous 还原"
            "自包含的完整题干、条件、数据、设问与本轮要求写入 sub_goal，并在 source_image_refs 中列出"
            "需要继承的历史图片编号（仅从 previous.window 的 image_refs 中选择，不要臆造）。"
        )
    images = list(preloaded_images) if preloaded_images is not None else _load_turn_images(owner, keys)
    step = proposal("edu.main-agent", payload, images=images or None)
    if (payload.get("worksheet_submission") and images and isinstance(step, MainAgentStep)
            and step.action == "run_skill" and step.skill == "edu.worksheet_review"
            and step.finish_reason != "needs_clarification"
            and components.COMPONENTS.get("edu.main-agent").provider != "bedrock"):
        # Repair only the missing submission within this planner deadline. Keep
        # original images and crop observations, without starting another skill.
        correction = {
            **payload, "skills": [], "general_tools": [], "general_tool_specs": [],
            "worksheet_guidance": "已选整页核对。只调用 check_written_arithmetic 或 check_written_page 提交可见作答，禁止再次选择技能。",
        }
        correction.pop("handoff_instruction", None)
        try:
            step = proposal("edu.main-agent", correction, images=images)
        except (ModelGatewayError, ValueError, TimeoutError) as error:
            raise WorksheetSubmissionUnavailable from error
        if (not isinstance(step, ReadBatch) or len(step.calls) != 1
                or step.calls[0].tool_id not in {"check_written_arithmetic", "check_written_page"}):
            raise WorksheetSubmissionUnavailable
    if isinstance(step, ReadBatch):
        if len(step.calls) != 1 or step.calls[0].tool_id != "web_search":
            return step
        arguments = dict(step.calls[0].arguments)
        policy = arguments.pop("teaching_policy")
        step = MainAgentStep(action="call_read_tool", search=arguments, teaching_policy=policy)
    effective_policy = resolve_effective_teaching_policy(normalized_role, step.teaching_policy)
    if normalized_role == "ward" and effective_policy in {"homework", "pronunciation"}:
        # Code-locked Ward guardrail: homework/pronunciation can never bypass tutoring via direct respond.
        return MainAgentStep(
            action="run_skill",
            skill="edu.homework_tutoring",
            sub_goal=step.sub_goal or content,
            source_image_refs=list(step.source_image_refs or ()),
            teaching_policy=effective_policy,
            problem_complexity=step.problem_complexity,
            off_sprint_topic=step.off_sprint_topic,
            finish_reason=step.finish_reason if step.finish_reason == "needs_clarification" else None,
        )
    if step.action == "call_read_tool" and not locked_skill:
        requested = "image.inspect_crop" if step.inspect_crop else "web.search" if step.search else None
        if requested not in general_tools:
            return MainAgentStep(action="respond", teaching_policy=effective_policy,
                                 answer="当前无法执行这次查询，请补充材料或换一种方式。")
    if locked_skill:
        return MainAgentStep(
            action="run_skill",
            skill=locked_skill,
            sub_goal=step.sub_goal or content,
            source_image_refs=list(step.source_image_refs or ()),
            teaching_policy=effective_policy,
            off_sprint_topic=step.off_sprint_topic,
        )
    if step.action == "run_skill" and step.skill not in {item["id"] for item in catalog}:
        return MainAgentStep(
            action="respond",
            answer="当前暂时无法使用这项能力。可以换一种方式继续探索。",
            teaching_policy=effective_policy,
        )
    if step.teaching_policy != effective_policy:
        return step.model_copy(update={"teaching_policy": effective_policy})
    return step


@configured_call
def run_general_step(
    *,
    content: str,
    keys: tuple[str, ...] | list[str] = (),
    previous: dict | None = None,
    role: str = "guardian",
    owner: str | None = None,
    tool_results: list[dict] | None = None,
):
    units = load_definitions().units
    unit = units["edu.general-agent"]
    general_tools, general_tool_specs = general_tool_specs_for(
        role,
        keys=keys,
        configured_tools=unit.tools,
        allow_tools=len(tool_results or []) < 2,
    )
    payload = {
        "message": content,
        "page_count": len(keys),
        "previous": previous or {},
        "tool_results": tool_results or [],
        "general_tools": general_tools,
        "general_tool_specs": general_tool_specs,
    }
    images = _load_turn_images(owner, keys)
    return proposal("edu.general-agent", payload, images=images or None)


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
    locked_skill=None,
):
    from app.application.agent_entry.role_policy import evaluate_role_policy

    units = load_definitions().units
    if "edu.skill-planner" not in units:
        return SkillChoice(skill=locked_skill or "edu.homework_tutoring")
    catalog = executable_catalog(evaluate_role_policy(role=role), planner_allowed_skills(units))
    general_tools, general_tool_specs = general_tool_specs_for(
        role,
        keys=keys,
        configured_tools=units["edu.general-agent"].tools if "edu.general-agent" in units else None,
        allow_tools=len(tool_results or []) < 2,
    )
    payload = {
        "message": content,
        "page_count": len(keys),
        "previous": previous or {},
        "skills": catalog,
        "tool_results": tool_results or [],
        "general_tools": general_tools,
        "general_tool_specs": general_tool_specs,
    }
    if completed_steps is not None:
        payload["completed_steps"] = completed_steps
    if remaining_skill_budget is not None:
        payload["remaining_skill_budget"] = remaining_skill_budget
    if locked_skill:
        payload["locked_skill"] = locked_skill
        payload["handoff_instruction"] = (
            f"目标技能已由用户显式锁定为 {locked_skill}。请返回 action=run_skill、skill={locked_skill}；"
            "若当前输入包含指代（如“这个题”“刚才那页”“上面第2问”）或信息不完整，必须结合 previous 还原"
            "自包含的完整题干、条件、数据、设问与本轮要求写入 sub_goal，并在 source_image_refs 中列出"
            "需要继承的历史图片编号（仅从 previous.window 的 image_refs 中选择，不要臆造）。"
        )
    choice = proposal("edu.skill-planner", payload)
    if locked_skill:
        return SkillChoice(
            action="run_skill",
            skill=locked_skill,
            sub_goal=choice.sub_goal or content,
            source_image_refs=list(getattr(choice, "source_image_refs", None) or ()),
        )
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
    if skill not in {"edu.lesson_pack", "edu.worksheet_review", "edu.creative_studio"}:
        return None
    from app.agent_runtime.registry import ToolContext
    from app.application.agent_entry.selected_skill import execute_selected_skill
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


_LESSON_AUTHORING_RULES = (
    "不要在 variants 题面中写入参考答案或解析；不要在 teaching_notes 中自行编造「核验答案」或未经独立求解的答案。"
    "每道变式题为独立完整题面。"
    "teaching_notes 必须使用结构化 Markdown 排版（## / ### 标题、无序/有序列表、**加粗**关键词、> 引用块展示范例或教学提示、必要时用 Markdown 表格做对比或流程），不要用【标题】堆砌纯文本，也不要在正文中手写虚构图片外链 ![](...)。"
    "若主题适合配图或结构图（如写作框架、知识思维导图、概念对比、实验/历史流程等），可在 visuals 中附带 1–2 项："
    "diagram（自包含简洁 SVG，含 viewBox 与清晰中文标注，填入 source 与 caption）或 illustration（场景配图，填入 prompt 与 caption）。"
)
_LESSON_REVISION_RULES = (
    "当前为局部修订：仅修改或替换用户明确要求改动的环节、配图或题目。"
    "未要求修改的原有 variants 题目必须按原顺序逐字保留，禁止删减题数或改写未点名的题目。"
)


def _extract_previous_visuals(previous: dict) -> list[dict]:
    blocks = previous.get("blocks") if isinstance(previous, dict) else None
    if not isinstance(blocks, list):
        return []
    return [
        dict(block)
        for block in blocks
        if isinstance(block, dict) and block.get("kind") in {"diagram", "illustration"}
    ]


def _materialize_lesson_visuals(
    visuals: list,
    previous_visuals: list[dict],
) -> list[dict]:
    """Convert LessonVisual proposals into verified diagram / illustration blocks."""
    if not visuals:
        return [dict(v) for v in previous_visuals]

    from app.application.capabilities.creative.creative_tools import verify_svg_diagram
    from app.application.capabilities.shared_tools.image_tools import call_image_model

    prev_illus_by_prompt: dict[str, dict] = {
        str(v.get("prompt") or "").strip(): v
        for v in previous_visuals
        if v.get("kind") == "illustration" and str(v.get("prompt") or "").strip() and v.get("data_url")
    }

    blocks: list[dict] = []
    for item in visuals:
        kind = getattr(item, "kind", None)
        caption = str(getattr(item, "caption", "") or "").strip()
        if kind == "diagram":
            svg_src = str(getattr(item, "source", "") or "").strip()
            ok, _err = verify_svg_diagram(svg_src)
            if not ok:
                continue
            blocks.append(
                {
                    "kind": "diagram",
                    "format": "svg",
                    "source": svg_src,
                    "caption": caption or "教学结构图",
                }
            )
        elif kind == "illustration":
            prompt = str(getattr(item, "prompt", "") or "").strip()
            if not prompt:
                continue
            cached = prev_illus_by_prompt.get(prompt)
            if cached is not None:
                reused = dict(cached)
                if caption:
                    reused["caption"] = caption
                blocks.append(reused)
                continue
            try:
                res = call_image_model(
                    prompt=prompt,
                    size="1024*1024",
                    unavailable_reason="image_provider_not_configured",
                    unavailable_message="当前环境未配置生图密钥",
                )
            except Exception:
                continue
            data_url = str(res.get("data_url") or "").strip() if isinstance(res, dict) else ""
            if res.get("status") == "ok" and data_url:
                blocks.append(
                    {
                        "kind": "illustration",
                        "data_url": data_url,
                        "caption": caption or "教学配图",
                        "prompt": prompt,
                    }
                )
    return blocks


def _extract_previous_variants(previous: dict) -> list[dict]:
    blocks = previous.get("blocks") if isinstance(previous, dict) else None
    if not isinstance(blocks, list):
        return []
    return [
        dict(block)
        for block in blocks
        if isinstance(block, dict) and block.get("kind") == "variant_question"
    ]


def _reconcile_lesson_variants(
    stems: list[str],
    previous_variants: list[dict],
) -> tuple[list[dict], tuple[str, ...]]:
    """Verify new/changed variants while preserving unchanged blocks verbatim on revision."""
    prev_by_stem: dict[str, dict] = {}
    for prev in previous_variants:
        key = str(prev.get("stem") or "").strip()
        if key and key not in prev_by_stem:
            prev_by_stem[key] = prev

    reused: dict[int, dict] = {}
    to_verify_indices: list[int] = []
    to_verify_items: list[dict] = []
    for idx, stem in enumerate(stems):
        key = stem.strip()
        prior = prev_by_stem.get(key)
        if prior is not None and not prior.get("needs_manual_review"):
            reused[idx] = dict(prior)
        else:
            to_verify_indices.append(idx)
            to_verify_items.append(
                {
                    "kind": "variant_question",
                    "label": str(idx + 1),
                    "stem": stem,
                    "legible": True,
                }
            )

    verified_new: list[dict] = []
    if to_verify_items:
        verified_new, _ = verified_blocks(to_verify_items)

    final_blocks: list[dict] = []
    new_iter = iter(verified_new)
    for idx in range(len(stems)):
        if idx in reused:
            final_blocks.append(reused[idx])
        else:
            final_blocks.append(next(new_iter))
    evidence = tuple(
        evidence_digest(block)
        for block in final_blocks
        if not block.get("needs_manual_review")
    )
    return final_blocks, evidence


def _build_lesson_pack_document(*, request: dict, previous: dict, images: tuple) -> Document:
    from app.agent_specs.runtime import notify_node_started
    from app.application.commands.workspace_documents import honest

    prev_variants = _extract_previous_variants(previous)
    prev_visuals = _extract_previous_visuals(previous)
    author_payload = {
        **request,
        "previous": previous,
        "authoring_rules": _LESSON_AUTHORING_RULES,
    }
    if prev_variants:
        author_payload["previous_variants"] = [
            {"index": i, "label": str(v.get("label") or i), "stem": str(v.get("stem") or "")}
            for i, v in enumerate(prev_variants, 1)
        ]
        author_payload["revision_rules"] = _LESSON_REVISION_RULES

    image_list = [image for image in images if image]
    notify_node_started("edu.lesson-author")
    lesson = proposal("edu.lesson-author", author_payload, image_list)
    notify_node_started("edu.verify-variants")
    blocks, evidence = _reconcile_lesson_variants(lesson.variants, prev_variants)
    visuals = _materialize_lesson_visuals(list(getattr(lesson, "visuals", None) or []), prev_visuals)
    candidate = Document(
        "lesson_pack", lesson.title,
        [{"kind": "teaching_notes", "text": lesson.teaching_notes}, *visuals, *blocks],
        images, evidence,
    )
    if not (blocks or lesson.teaching_notes.strip()) or not honest("write", candidate):
        raise HTTPException(422, "备课内容未通过核验，原稿已保留。")
    if previous.get("revision_target"):
        from app.application.capabilities.creative.creative_studio import (
            review_delivery,
        )

        reason = review_delivery(
            request["request"], previous, previous["title"], candidate.blocks, images
        )
        if reason:
            raise HTTPException(
                422, "局部修改未通过整体复核，原稿已保留：" + str(reason)[:300]
            )
    return candidate


def build_document(*, owner, content, keys, skill, previous, source_images=None, tool_context=None):
    from app.agent_specs.runtime import notify_node_started
    from app.application.capabilities.shared_tools.core_tools import build_default_registries

    _, skills = build_default_registries()
    request = {"request": content, "skill_instructions": skills.get(skill).instructions}
    images = (
        tuple(source_images)
        if source_images is not None
        else tuple(_image(owner, key) for key in keys)
    )
    if skill == "edu.creative_studio":
        notify_node_started("edu.creative-author")
        from app.application.capabilities.creative.creative_studio import build_creative_document

        if any(image is None for image in images):
            raise HTTPException(422, "创作所需的原图不可用，请重新上传")
        return build_creative_document(
            content=content, previous=previous or {}, images=images,
            owner=owner, tool_context=tool_context,
        )
    if skill == "edu.lesson_pack":
        return _build_lesson_pack_document(
            request=request,
            previous=previous or {},
            images=images,
        )
    if not keys:
        raise HTTPException(422, "请按顺序上传需要批改的作业页")
    notify_node_started("edu.worksheet-page")
    items = []
    for page_no, image in enumerate(images, 1):
        items.extend(read_grading_page(request, page_no, image))
    notify_node_started("edu.verify-grading")
    blocks, evidence = verified_blocks(items, request=content)
    return Document("grading_report", "作业批改诊断", blocks, images, evidence)



def read_grading_page(request, page_no, image, *, retry_errors=False):
    items = []
    try:
        page = (
            proposal("edu.worksheet-page", {**request, "page": page_no}, [image])
            if image
            else None
        )
    except ModelGatewayError:
        if retry_errors:
            raise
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
    return items
