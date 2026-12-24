"""Execute model-selected single or composite skills with domain-owned delivery results."""

from dataclasses import dataclass, replace
from hashlib import sha256
import json
from typing import Any

from fastapi import HTTPException

from app.agent_runtime.budget import TurnBudget
from app.infrastructure.ai.native_tools import ReadBatch
from app.agent_runtime.gates import GateRunner
from app.agent_runtime.loop import EduAgentOrchestrator, OrchestratorStep
from app.agent_runtime.registry import ToolContext
from app.application.capabilities.shared_tools.core_tools import build_default_registries

MAX_SKILLS_PER_TURN = 3
_COURSEWARE_ACTION_TEXT = "打开课件编辑器，生成并核验这份交互课件。"
_COURSEWARE_STARTED_TEXT = "已开始制作交互课件，完成后会自动展示。"
_COURSEWARE_REVISED_TEXT = "已开始修订当前交互课件，完成后会自动更新版本。"


@dataclass(frozen=True)
class CompositeTurnOutcome:
    grading_request: str | None = None
    documents: tuple[Any, ...] = ()
    document_targets: tuple[str | None, ...] = ()
    reply: dict[str, Any] | None = None
    recommend_courseware: bool = False
    courseware_prompt: str | None = None
    courseware_id: str | None = None
    courseware_revision_id: str | None = None
    summary_content: str | None = None
    completed_skills: tuple[str, ...] = ()
    partial_failure_note: str | None = None


def _read_step(choice):
    if choice.inspect_crop:
        args = choice.inspect_crop.model_dump()
        args["image_ref"] = str(args["image_ref"])
        return OrchestratorStep(action="call_tool", tool_id="image.inspect_crop", tool_args=args)
    if choice.search:
        return OrchestratorStep(action="call_tool", tool_id="web.search", tool_args=choice.search.model_dump())
    return None


@dataclass
class WardReadResults:
    """Only server-resolved tool results, kept outside the model and transcript."""
    reviewed_page: str | None = None
    worksheet_counts: list[int | None] | None = None
    cropped: bool = False
    searcher: Any = None
    photo_ref: str | None = None


def _read_observations(state, preloaded_images):
    observations, images = [], list(preloaded_images)
    for result in state["tool_results"]:
        data = dict(result["data"])
        if result["tool_id"] == "image.inspect_crop" and (crop := data.pop("data_url", None)):
            images.append(crop)
        observations.append({**result, "data": data})
    return observations, images


def plan_ward_turn(*, owner, content, keys, previous, preloaded_images, locked_skill=None, reads=None):
    """Only read tools may run during routing. The coordinator owns all writes."""
    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.capabilities.workspace.education_workspace import WorksheetSubmissionUnavailable, run_main_step

    tools, skills = build_default_registries()
    calls = []
    choice = None
    page = None
    from app.application.capabilities.tutoring.worksheet_delivery import VISUAL_REVIEW_SECONDS

    reserve = VISUAL_REVIEW_SECONDS if len(preloaded_images) == 1 else 5
    budget = TurnBudget.start(20 + reserve, reserve)

    def plan(state):
        nonlocal choice, page
        if state["force_respond"]:
            from app.application.agent_entry.delivery import UNVERIFIED
            choice = MainAgentStep(action="respond", teaching_policy="standard", answer=UNVERIFIED)
            return OrchestratorStep(action="respond", content=choice.action)
        observations, images = _read_observations(state, preloaded_images)
        try:
            choice = run_main_step(
                content=content, keys=keys, previous=previous, role="ward", owner=owner,
                preloaded_images=images, locked_skill=locked_skill, tool_results=observations,
            )
        except WorksheetSubmissionUnavailable:
            from app.application.agent_entry.delivery import UNVERIFIED

            if reads is None:
                raise
            reads.reviewed_page = UNVERIFIED
            choice = MainAgentStep(action="respond", teaching_policy="homework", answer=UNVERIFIED)
        if isinstance(choice, ReadBatch):
            if len(choice.calls) == 1 and choice.calls[0].tool_id == "recall_worksheet_review":
                from app.application.capabilities.tutoring.worksheet_delivery import recall_counts

                window = (previous or {}).get("window") or []
                if reads is not None and not keys and not locked_skill and window and window[-1].get("role") == "assistant":
                    reads.reviewed_page = recall_counts(window[-1].get("worksheet_counts"))
                if not reads or not reads.reviewed_page:
                    raise ValueError("no approved worksheet in previous turn")
                choice = MainAgentStep(action="respond", teaching_policy="homework", answer=reads.reviewed_page)
                return OrchestratorStep(action="respond", content=choice.action)
            if len(choice.calls) == 1 and choice.calls[0].tool_id in {"check_written_arithmetic", "check_written_page"}:
                from app.agent_specs.worksheet_review import ArithmeticPage, MixedPage
                from app.application.agent_entry.delivery import UNVERIFIED

                if reads is not None and len(keys) == len(preloaded_images) == 1 and preloaded_images[0]:
                    schema = MixedPage if choice.calls[0].tool_id == "check_written_page" else ArithmeticPage
                    page = schema.model_validate(choice.calls[0].arguments)
                choice = MainAgentStep(action="respond", teaching_policy="homework", answer=UNVERIFIED)
                return OrchestratorStep(action="respond", content=choice.action)
            return OrchestratorStep(action="read_batch", read_calls=choice.calls)
        if choice.action == "call_read_tool":
            step = _read_step(choice)
            spec = tools.get_spec(step.tool_id) if step else None
            if (choice.teaching_policy == "standard" and spec and spec.access == "read"
                    and step not in calls and len(calls) < 2):
                calls.append(step)
                return step
            choice = MainAgentStep(action="respond", teaching_policy=choice.teaching_policy,
                                   answer="暂时没有查到更多可靠资料，可以换个角度继续探索。")
        # The coordinator consumes a decision, never an unguarded model reply.
        return OrchestratorStep(action="respond", content=choice.action)

    def protected_route(phase, candidate):
        if phase != "respond" or not choice or candidate.content != choice.action:
            return False
        if (page is not None or (reads and reads.reviewed_page)) and choice.action == "respond":
            return True
        return choice.teaching_policy == "standard" or (
            choice.action == "run_skill" and choice.skill == "edu.homework_tutoring"
        )

    engine = EduAgentOrchestrator(
        tool_registry=tools, skill_registry=skills, max_steps=3, max_gate_repairs=0,
        gates=GateRunner({"tutoring.answer_protection": protected_route}),
    )
    ctx = ToolContext(actor_id=owner, actor_role="ward", extras={"source_images": preloaded_images})
    outcome = engine.run(
        ctx=ctx,
        message=content, attachments=keys, planner=plan, budget=budget,
    )
    if outcome.status != "completed" or not choice:
        return MainAgentStep(action="run_skill", skill="edu.homework_tutoring", teaching_policy="homework")
    if page is not None and reads is not None:
        from app.application.agent_entry.delivery import UNVERIFIED
        from app.application.capabilities.tutoring.worksheet_delivery import review_page
        from app.bootstrap.math_engine import math_engine
        from app.infrastructure.ai.client import model_time_budget
        from app.infrastructure.ai.errors import ModelGatewayError
        from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

        receipt = []
        # Work stops before the reserve. Only the independent gate may spend it.
        try:
            with model_time_budget(budget.remaining(delivery=True)):
                approved = review_page(
                    page, image=preloaded_images[0], question=content, previous=previous or {},
                    engine=math_engine(), judge=QwenLeakJudge(bounded_review=True), receipt=receipt,
                )
        except (ValueError, TimeoutError, OSError, ModelGatewayError):
            approved = None
        reads.worksheet_counts = receipt if approved else None
        reads.reviewed_page = approved or UNVERIFIED
        return choice.model_copy(update={"answer": reads.reviewed_page})
    if reads is not None and choice.action == "respond" and choice.teaching_policy == "standard":
        for result in outcome.tool_results:
            if result.status != "ok":
                continue
            if result.tool_id == "image.inspect_crop" and result.data.get("data_url"):
                reads.cropped = True
            if result.tool_id == "web.search":
                for row in result.data.get("results") or []:
                    if isinstance(row, dict) and isinstance(row.get("photo_ref"), str):
                        reads.searcher = ctx.extras.get("web_search")
                        reads.photo_ref = row["photo_ref"]
                        break
        if reads.photo_ref and choice.answer:
            clean = _strip_internal_photo_refs(choice.answer)
            choice = choice.model_copy(update={"answer": clean or None})
    return choice


def _executable_ids(role, tools, skills):
    from app.application.agent_entry.role_policy import evaluate_role_policy
    from app.application.capabilities.workspace.education_workspace import (
        executable_catalog, planner_allowed_skills,
    )

    return {
        item["id"] for item in executable_catalog(
            evaluate_role_policy(role=role), planner_allowed_skills(), registries=(tools, skills)
        )
    }


def execute_selected_skill(
    *,
    role,
    owner,
    thread_id,
    message,
    attachments,
    skill,
    tool,
    arguments,
    invoke,
    gates,
    summarize,
):
    result = None
    failure = None

    def command(_args, _context):
        nonlocal result, failure
        try:
            result = invoke()
        except Exception as error:
            failure = error
            raise
        return {"completed": True}

    def planner(state):
        if state["tool_results"] and state["tool_results"][-1]["status"] != "ok":
            # The domain command owns retries. Replaying it here can repeat writes
            # or restart progress after the caller's deadline has expired.
            if failure is not None:
                raise failure
            if result is not None:
                return OrchestratorStep(action="respond", content=summarize(result))
            raise RuntimeError("selected skill command failed")
        if not state["active_skill"]:
            return OrchestratorStep(action="load_skill", skill_id=skill)
        if result is None:
            return OrchestratorStep(
                action="call_tool", tool_id=tool, tool_args=arguments
            )
        return OrchestratorStep(action="respond", content=summarize(result))

    def handler(check):
        def evaluate(phase, step):
            if phase == "write":
                return (
                    step.tool_id == tool
                    and step.tool_args == arguments
                    and check(phase, None)
                )
            return (
                result is not None
                and step.content == summarize(result)
                and check(phase, result)
            )

        return evaluate

    tools, skills = build_default_registries()
    if skill not in _executable_ids(role, tools, skills):
        raise HTTPException(403, "skill not permitted")
    orchestrator = EduAgentOrchestrator(
        tool_registry=tools,
        skill_registry=skills,
        gates=GateRunner({name: handler(check) for name, check in gates.items()}),
    )
    run = orchestrator.run(
        ctx=ToolContext(
            actor_role=role, actor_id=owner, thread_id=thread_id, extras={tool: command}
        ),
        message=message,
        attachments=attachments,
        planner=planner,
    )
    if failure is not None:
        raise failure
    if run.status != "completed":
        raise RuntimeError("selected skill did not pass its execution gates")
    return result


def _strip_internal_photo_refs(text: str) -> str:
    """Remove internal `![alt](photo_ref:...)` markdown links when inline media[] is attached."""
    import re

    cleaned = re.sub(r"!\[[^\]]*\]\(\s*photo_ref:[^)]+\)", "", text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _collect_inline_media(
    tool_results: list[dict[str, Any]],
    searcher: Any,
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Materialize validated inline ChatMediaItem[] (image/audio/video) from tool results."""
    import base64

    items: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for entry in tool_results:
        if entry.get("status") != "ok":
            continue
        data = entry.get("data") or {}
        if not isinstance(data, dict):
            continue
        for row in data.get("results") or ():
            if len(items) >= limit:
                return items
            if not isinstance(row, dict):
                continue
            ref = row.get("photo_ref")
            if isinstance(ref, str) and ref and searcher is not None:
                try:
                    source_url, source_title, jpeg = searcher.photo(ref)
                except Exception:  # noqa: BLE001 - drop unreachable/invalid candidate
                    continue
                digest = sha256(jpeg).hexdigest()[:16]
                if digest in seen_keys:
                    continue
                seen_keys.add(digest)
                items.append(
                    {
                        "kind": "image",
                        "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
                        "title": str(row.get("title") or source_title or "参考图片"),
                        "source_title": str(source_title or ""),
                        "source_url": str(source_url or ""),
                        "mime_type": "image/jpeg",
                    }
                )
                continue
            kind = row.get("kind")
            url = row.get("url")
            if (
                isinstance(kind, str)
                and kind in {"image", "audio", "video"}
                and isinstance(url, str)
                and url.startswith(("https://", "data:", "/api/"))
            ):
                if url in seen_keys:
                    continue
                seen_keys.add(url)
                item: dict[str, Any] = {
                    "kind": kind,
                    "url": url,
                    "title": str(row.get("title") or ""),
                    "source_title": str(row.get("source_title") or ""),
                    "source_url": str(row.get("source_url") or ""),
                }
                for opt in ("poster_url", "duration_ms", "mime_type"):
                    if row.get(opt) is not None:
                        item[opt] = row[opt]
                items.append(item)
    return items


def adult_reply(
    *,
    role,
    owner,
    thread_id,
    message,
    attachments,
    skill,
    invoke,
    choice=None,
    previous=None,
):
    """Courseware generation starts when the adult opens its editor from the turn."""
    from app.application.agent_entry.role_policy import ADULT_ROLES

    if role not in ADULT_ROLES:
        raise ValueError("adult identity required")
    if skill == "edu.homework_tutoring":
        reply = invoke()
        if not reply or not reply.get("content"):
            raise ValueError("adult explanation produced no content")
        return reply
    action_text = "打开课件编辑器，生成并核验这份交互课件。"
    is_courseware = skill == "edu.interactive_courseware"
    if not is_courseware and skill != "general":
        raise ValueError("unsupported adult reply skill")
    reply = None
    ctx_extras: dict[str, Any] = {}

    def planner(state):
        nonlocal reply
        if is_courseware and not state["active_skill"]:
            return OrchestratorStep(action="load_skill", skill_id=skill)
        if skill == "general" and choice is not None:
            from app.application.capabilities.workspace.education_workspace import choose_skill

            results = state["tool_results"]
            step = (
                choose_skill(
                    content=message,
                    keys=attachments,
                    previous=previous,
                    role=role,
                    tool_results=results,
                )
                if results
                else choice
            )
            if step.skill == "general" and step.search and len(results) < 2:
                return OrchestratorStep(
                    action="call_tool",
                    tool_id="web.search",
                    tool_args=step.search.model_dump(),
                )
            media_items = _collect_inline_media(results, ctx_extras.get("web_search"))
            if (
                step.skill == "general"
                and (step.answer or media_items)
                and not step.search
                and not attachments
            ):
                answer_text = step.answer or "已为你找到以下相关媒体资料，供参考："
                reply = {"content": answer_text, "act": "answer"}
                if media_items:
                    reply["media"] = media_items
                return OrchestratorStep(action="respond", content=answer_text)
        reply = (
            {"content": action_text, "recommend_courseware": True}
            if is_courseware
            else invoke()
        )
        if skill == "general" and isinstance(reply, dict):
            media_items = _collect_inline_media(
                state["tool_results"], ctx_extras.get("web_search")
            )
            if media_items and not reply.get("media"):
                reply = {**reply, "media": media_items}
        return OrchestratorStep(action="respond", content=reply["content"])

    def editor_link_only(phase, candidate):
        return (
            phase == "respond"
            and candidate.content == action_text
            and candidate.artifact_id is None
        )

    tools, skills = build_default_registries()
    agent = EduAgentOrchestrator(
        tool_registry=tools,
        skill_registry=skills,
        gates=GateRunner(
            {
                "artifact.verification_honesty": editor_link_only,
                "media.script_sandbox_prerun": editor_link_only,
            }
        ),
    )
    run = agent.run(
        ctx=ToolContext(
            actor_role=role,
            actor_id=owner,
            thread_id=thread_id,
            extras=ctx_extras,
        ),
        message=message,
        attachments=attachments,
        planner=planner,
    )
    if run.status != "completed" or reply is None:
        raise RuntimeError("adult reply did not pass its execution gates")
    return reply


def run_adult_composite_turn(
    *,
    role,
    owner,
    thread_id,
    message,
    attachments,
    previous,
    invoke_domain,
    create_courseware=None,
    revise_courseware=None,
    active_artifact=None,
    materials=None,
    skill_hint=None,
    initial_choice=None,
    requested_skills=(),
    authorized_history_images=None,
    max_skills: int = MAX_SKILLS_PER_TURN,
    command_scope: str | None = None,
    allow_batch_grading: bool = False,
) -> CompositeTurnOutcome:
    """Two-tier bounded composite loop: LLM chooses next skill or finish; code enforces ceilings."""
    from app.application.agent_entry.handoff_context import effective_attachments_for_step

    if materials and materials.texts:
        previous = {**(previous or {}), "selected_materials": materials.texts}
    from app.application.agent_entry.role_policy import ADULT_ROLES
    from app.application.commands.workspace_documents import honest
    from app.application.capabilities.workspace import education_workspace as ws

    if role not in ADULT_ROLES:
        raise ValueError("adult identity required")

    from app.application.capabilities.creative.creative_photos import PhotoUnavailable

    from app.application.capabilities.workspace.fragments import collect

    fragments = {}
    documents: list[Any] = []
    document_targets: list[str | None] = []
    completed_steps: list[dict[str, Any]] = []
    executed_skills: list[str] = []
    # Scoped to this turn (and hence one active version/anchor). Reserve only
    # after load_skill, since loading and dispatch use two planner passes.
    dispatched: set[tuple[str, str, tuple[str, ...], bool]] = set()
    recommend_courseware = False
    courseware_prompt: str | None = None
    courseware_id: str | None = None
    courseware_revision_id: str | None = None
    grading_request = None
    domain_reply: dict[str, Any] | None = None
    summary_content: str | None = None
    partial_failure_note: str | None = None
    first_failure: Exception | None = None
    pending_choice = initial_choice
    in_general_mode = False
    search_count = 0
    resolved_handoffs: dict[str, tuple[str, list[str]]] = {}

    def _resolve_locked_handoff(target_skill: str) -> tuple[str, list[str]]:
        if target_skill in resolved_handoffs:
            return resolved_handoffs[target_skill]
        if not previous or (materials and (materials.texts or materials.keys)):
            resolved_handoffs[target_skill] = (message, [])
            return message, []
        try:
            if ws.has_main_agent():
                resolved = ws.run_main_step(
                    content=message,
                    keys=attachments,
                    previous=previous,
                    role=role,
                    owner=owner,
                    locked_skill=target_skill,
                    completed_steps=list(completed_steps) if completed_steps else None,
                )
            else:
                resolved = ws.choose_skill(
                    content=message,
                    keys=attachments,
                    previous=previous,
                    role=role,
                    locked_skill=target_skill,
                    completed_steps=list(completed_steps) if completed_steps else None,
                )
            goal = resolved.sub_goal or message
            refs = list(getattr(resolved, "source_image_refs", None) or ())
        except Exception:  # noqa: BLE001 - never block explicit button/retry if planner fails
            goal, refs = message, []
        resolved_handoffs[target_skill] = (goal, refs)
        return goal, refs

    def _effective_action(choice):
        if choice.action is not None:
            return choice.action
        if completed_steps:
            # Legacy planner schema without `action` cannot signal finish; stop after 1 skill.
            return "finish"
        if choice.skill == "general":
            if (choice.search or choice.inspect_crop) and search_count < 2:
                return "call_read_tool"
            if choice.answer and not attachments:
                return "finish"
            return "general_reply"
        return "run_skill"

    def _default_summary() -> str:
        parts: list[str] = []
        parts.extend(ws.delivery_summary(doc) for doc in documents)
        if courseware_id:
            parts.append(_COURSEWARE_STARTED_TEXT)
        elif recommend_courseware:
            parts.append(_COURSEWARE_ACTION_TEXT)
        if partial_failure_note:
            parts.append(partial_failure_note)
        return "\n".join(parts) if parts else _COURSEWARE_ACTION_TEXT

    def _respond():
        nonlocal summary_content
        if not partial_failure_note and completed_steps and all(step.get("intermediate_only") for step in completed_steps):
            raise HTTPException(422, "已完成中间步骤，最终交付物尚未生成")
        if documents or recommend_courseware or courseware_id:
            # Build delivery text from the artifacts that passed the domain gate.
            summary_content = _default_summary()
            if documents and pending_choice and pending_choice.finish_reason == "precondition_unmet":
                summary_content += "\n后续任务的触发条件未满足。"
        return OrchestratorStep(action="respond", content=summary_content)

    def _merged_previous() -> dict[str, Any]:
        merged = dict(previous or {})
        if completed_steps:
            merged["completed_steps"] = list(completed_steps)
        return merged

    def _artifact_command(args, _context):
        nonlocal first_failure, partial_failure_note, courseware_id, courseware_revision_id, courseware_prompt
        nonlocal domain_reply, summary_content, grading_request
        target_skill = args["skill_id"]
        sub_goal = args.get("sub_goal") or message
        if materials is not None and target_skill != "edu.interactive_courseware":
            sub_goal = materials.include(sub_goal)
        step_attachments = (
            list(args["attachment_keys"])
            if "attachment_keys" in args
            else list(attachments)
        )
        if target_skill == "edu.interactive_courseware" and (
            create_courseware is not None or revise_courseware is not None
        ):
            can_revise_active = (
                revise_courseware is not None
                and isinstance(active_artifact, dict)
                and active_artifact.get("artifact_type") == "interactive_courseware"
                and bool(active_artifact.get("artifact_id"))
                and isinstance(active_artifact.get("base_version_no"), int)
                and isinstance(active_artifact.get("expected_state_revision"), int)
                and not step_attachments
                and "edu.interactive_courseware" not in requested_skills
                and args.get("action") != "create"
            )
            if can_revise_active:
                from app.contexts.tutoring.domain.mentor_courseware import CoursewareDomainError

                try:
                    rev = revise_courseware(
                        courseware_id=str(active_artifact["artifact_id"]),
                        instruction=(message or sub_goal).strip()[:1200],
                        base_version_no=int(active_artifact["base_version_no"]),
                        expected_state_revision=int(active_artifact["expected_state_revision"]),
                        target_step_id=active_artifact.get("target_anchor_id"),
                    )
                except CoursewareDomainError as exc:
                    domain_reply = {"content": exc.message, "mode": "guardian_explain"}
                    summary_content = exc.message
                    return {"completed": False, "error": exc.code, "message": exc.message}
                except Exception as exc:
                    if completed_steps:
                        partial_failure_note = "已完成前置产物，后续步骤暂不可用，可稍后重试。"
                        return {"completed": False, "partial_failure": True}
                    first_failure = exc
                    raise
                courseware_id = str(rev["courseware_id"])
                courseware_revision_id = str(rev["revision_id"])
                courseware_prompt = (message or sub_goal).strip()[:240]
                summary_content = _COURSEWARE_REVISED_TEXT
                executed_skills.append(target_skill)
                summary = {
                    "kind": "interactive_courseware",
                    "courseware_id": courseware_id,
                    "revision_id": courseware_revision_id,
                    "generation_status": "revising",
                    "prompt": courseware_prompt,
                }
                completed_steps.append(
                    {
                        "step": len(completed_steps) + 1,
                        "skill_id": target_skill,
                        "status": "completed",
                        "summary": summary,
                    }
                )
                return {"completed": True, "summary": summary}

            if create_courseware is not None:
                try:
                    cid = create_courseware(
                        prompt_text=sub_goal, attachment_keys=step_attachments
                    )
                except Exception as exc:
                    if completed_steps:
                        partial_failure_note = "已完成前置产物，后续步骤暂不可用，可稍后重试。"
                        return {"completed": False, "partial_failure": True}
                    first_failure = exc
                    raise
                courseware_id = cid
                courseware_prompt = sub_goal
                executed_skills.append(target_skill)
                summary = {
                    "kind": "interactive_courseware",
                    "courseware_id": cid,
                    "generation_status": "drafting",
                    "prompt": sub_goal[:240],
                }
                completed_steps.append(
                    {
                        "step": len(completed_steps) + 1,
                        "skill_id": target_skill,
                        "status": "completed",
                        "summary": summary,
                    }
                )
                return {"completed": True, "summary": summary}
        try:
            merged_prev = {**_merged_previous(), "original_request": message}
            if args.get("tool_results"):
                merged_prev = {
                    **merged_prev,
                    "tool_results": list(args["tool_results"]),
                }
            if fragments and target_skill == "edu.creative_studio":
                merged_prev["available_fragments"] = [
                    item.describe(ref) for ref, item in fragments.items()
                ]
                _context = replace(_context, extras={**_context.extras, "turn_fragments":dict(fragments)})
            if command_scope and target_skill == "edu.creative_studio":
                identity = [command_scope, target_skill, sub_goal.strip(), step_attachments,
                            active_artifact, bool(args.get("intermediate_only"))]
                step_id = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
                _context = replace(_context, extras={**_context.extras, "step_id": step_id})
            if (allow_batch_grading and target_skill == "edu.worksheet_review"
                    and len(step_attachments) >= 3 and step_attachments == list(attachments)
                    and not args.get("target_artifact_id") and not args.get("intermediate_only")
                    and not documents and not courseware_id and len(requested_skills) <= 1):
                grading_request = sub_goal
                summary_content = f"已收到 {len(step_attachments)} 页作业，正在逐页批改。"
                domain_reply = {"content": summary_content, "grading_status": "pending"}
                return {"completed": False, "delivery_status": "pending"}
            doc = ws.build_document(
                owner=owner,
                content=sub_goal,
                keys=step_attachments,
                skill=target_skill,
                previous=merged_prev,
                **({"tool_context": _context} if target_skill == "edu.creative_studio" else {}),
            )
            if not honest("write", doc):
                raise HTTPException(422, "无法交付尚未核验的产物")
        except PhotoUnavailable as error:
            domain_reply = error.reply()
            first_failure = error
            partial_failure_note = domain_reply["content"]
            return {"completed": False, "delivery_status": "not_completed"}
        except Exception as exc:
            if documents or courseware_id or recommend_courseware:
                partial_failure_note = "已完成前置产物，后续步骤暂不可用，可稍后重试。"
                return {"completed": False, "partial_failure": True}
            first_failure = exc
            raise
        if not args.get("intermediate_only"):
            dup_title = any(
                existing.kind == doc.kind and existing.title.strip() == doc.title.strip()
                for existing in documents
            )
            if not dup_title:
                documents.append(doc)
                document_targets.append(args.get("target_artifact_id"))
        executed_skills.append(target_skill)
        fragments.update(collect(doc, target_skill, len(completed_steps)+1, owner))
        summary = ws.summarize_document(doc)
        completed_steps.append(
            {
                "step": len(completed_steps) + 1,
                "skill_id": target_skill,
                "sub_goal": sub_goal.strip(),
                "intermediate_only": bool(args.get("intermediate_only")),
                "status": "completed",
                "summary": summary,
            }
        )
        return {"completed": True, "summary": summary}

    def planner(state):
        nonlocal pending_choice, in_general_mode, search_count, recommend_courseware, courseware_prompt
        nonlocal domain_reply, summary_content, partial_failure_note, first_failure

        if partial_failure_note is not None:
            summary_content = _default_summary()
            return _respond()

        if "edu.homework_tutoring" in executed_skills and domain_reply is not None:
            summary_content = domain_reply["content"]
            return _respond()

        if in_general_mode:
            gen_step = ws.run_general_step(
                content=message,
                keys=attachments,
                previous=previous,
                role=role,
                owner=owner,
                tool_results=state["tool_results"],
            )
            if gen_step.action == "call_read_tool" and search_count < 2:
                read = _read_step(gen_step)
                if read:
                    search_count += 1
                    return read
            media_items = _collect_inline_media(
                state["tool_results"], composite_extras.get("web_search")
            )
            if gen_step.answer or media_items:
                raw_text = gen_step.answer or "已为你找到以下相关媒体资料，供参考："
                answer_text = _strip_internal_photo_refs(raw_text) if media_items else raw_text
                domain_reply = {"content": answer_text or "已为你找到以下相关图片，供参考：", "act": "answer"}
                if media_items:
                    domain_reply["media"] = media_items
                summary_content = domain_reply["content"]
                return _respond()
            domain_reply = invoke_domain()
            summary_content = domain_reply["content"]
            return _respond()

        step_image_refs: list[str] = []
        if requested_skills:
            if len(completed_steps) >= len(requested_skills):
                summary_content = _default_summary()
                return _respond()
            target = requested_skills[len(completed_steps)]
            sub_goal, step_image_refs = _resolve_locked_handoff(target)
            if target == "edu.interactive_courseware":
                # Carry only checked corrections from this turn into the teaching handoff.
                corrections = [
                    item["stem"]
                    for step in completed_steps
                    for item in step["summary"].get("wrong_items", [])
                ]
                if corrections:
                    sub_goal = (
                        sub_goal[:1200]
                        + "\n已核验的错题：\n"
                        + "\n".join(corrections)[:1100]
                    )
            action = "run_skill"
        elif skill_hint:
            if completed_steps:
                summary_content = (
                    domain_reply["content"]
                    if domain_reply is not None
                    else (
                        ws.delivery_summary(documents[0])
                        if len(documents) == 1 and not recommend_courseware and not courseware_id
                        else _default_summary()
                    )
                )
                return _respond()
            target = skill_hint
            sub_goal, step_image_refs = _resolve_locked_handoff(target)
            action = "run_skill"
        else:
            if ws.has_main_agent() and pending_choice is None:
                if len(executed_skills) >= max_skills:
                    summary_content = _default_summary()
                    return _respond()
                main_kwargs: dict[str, Any] = {
                    "content": message,
                    "keys": attachments,
                    "previous": previous,
                    "role": role,
                    "owner": owner,
                    "tool_results": state["tool_results"] if not completed_steps else None,
                }
                if "source_images" in composite_extras and not completed_steps:
                    observations, images = _read_observations(state, composite_extras["source_images"])
                    main_kwargs.update(tool_results=observations, preloaded_images=images)
                if completed_steps:
                    main_kwargs["completed_steps"] = list(completed_steps)
                    main_kwargs["remaining_skill_budget"] = max_skills - len(executed_skills)
                main_step = ws.run_main_step(**main_kwargs)

                if isinstance(main_step, ReadBatch):
                    if attachments and "source_images" not in composite_extras:
                        composite_extras["source_images"] = ws._load_turn_images(owner, attachments)
                    search_count += 1
                    return OrchestratorStep(action="read_batch", read_calls=main_step.calls)
                if main_step.action == "call_read_tool" and search_count < 2:
                    read = _read_step(main_step)
                    if read:
                        search_count += 1
                        return read

                if main_step.action == "respond" or not main_step.skill:
                    media_items = _collect_inline_media(
                        state["tool_results"], composite_extras.get("web_search")
                    )
                    if main_step.answer or media_items:
                        raw_text = main_step.answer or "已为你找到以下相关媒体资料，供参考："
                        answer_text = (
                            _strip_internal_photo_refs(raw_text) if media_items else raw_text
                        )
                        summary_content = answer_text or "已为你找到以下相关图片，供参考："
                        if (
                            not documents
                            and not recommend_courseware
                            and not courseware_id
                            and domain_reply is None
                        ):
                            domain_reply = {"content": summary_content, "act": "answer"}
                            if media_items:
                                domain_reply["media"] = media_items
                    elif documents or recommend_courseware or courseware_id:
                        summary_content = (
                            ws.delivery_summary(documents[0])
                            if len(documents) == 1 and not recommend_courseware and not courseware_id
                            else _default_summary()
                        )
                    else:
                        domain_reply = invoke_domain()
                        summary_content = domain_reply["content"]
                    return _respond()

                pending_choice = main_step
                action = "run_skill"
                target = main_step.skill
                sub_goal = main_step.sub_goal or message
                step_image_refs = list(main_step.source_image_refs or ())
            else:
                if pending_choice is None:
                    if len(executed_skills) >= max_skills:
                        summary_content = _default_summary()
                        return _respond()
                    planner_kwargs: dict[str, Any] = {
                        "content": message,
                        "keys": attachments,
                        "previous": previous,
                        "role": role,
                        "tool_results": state["tool_results"] if not completed_steps else None,
                    }
                    if completed_steps:
                        planner_kwargs["completed_steps"] = list(completed_steps)
                        planner_kwargs["remaining_skill_budget"] = max_skills - len(executed_skills)
                    pending_choice = ws.choose_skill(**planner_kwargs)

                action = _effective_action(pending_choice)
                target = pending_choice.skill
                sub_goal = pending_choice.sub_goal or message
                step_image_refs = list(getattr(pending_choice, "source_image_refs", None) or ())

                if action == "finish" or action == "respond":
                    media_items = _collect_inline_media(
                        state["tool_results"], composite_extras.get("web_search")
                    )
                    if pending_choice.answer or media_items:
                        raw_text = pending_choice.answer or "已为你找到以下相关媒体资料，供参考："
                        answer_text = (
                            _strip_internal_photo_refs(raw_text) if media_items else raw_text
                        )
                        summary_content = answer_text or "已为你找到以下相关图片，供参考："
                        if not documents and not recommend_courseware and not courseware_id and domain_reply is None:
                            domain_reply = {"content": summary_content, "act": "answer"}
                            if media_items:
                                domain_reply["media"] = media_items
                    else:
                        summary_content = (
                            ws.delivery_summary(documents[0])
                            if len(documents) == 1 and not recommend_courseware and not courseware_id
                            else _default_summary()
                        )
                    return _respond()

                if action == "call_read_tool" and search_count < 2:
                    read = _read_step(pending_choice)
                    if read:
                        search_count += 1
                        pending_choice = None
                        return read

                if action == "general_reply" or target == "general":
                    if not completed_steps:
                        if ws.has_general_agent():
                            in_general_mode = True
                            gen_step = ws.run_general_step(
                                content=message,
                                keys=attachments,
                                previous=previous,
                                role=role,
                                owner=owner,
                                tool_results=state["tool_results"],
                            )
                            if gen_step.action == "call_read_tool" and search_count < 2:
                                read = _read_step(gen_step)
                                if read:
                                    search_count += 1
                                    return read
                            media_items = _collect_inline_media(
                                state["tool_results"], composite_extras.get("web_search")
                            )
                            if gen_step.answer or media_items:
                                raw_text = gen_step.answer or "已为你找到以下相关媒体资料，供参考："
                                answer_text = _strip_internal_photo_refs(raw_text) if media_items else raw_text
                                domain_reply = {"content": answer_text or "已为你找到以下相关图片，供参考：", "act": "answer"}
                                if media_items:
                                    domain_reply["media"] = media_items
                                summary_content = domain_reply["content"]
                                return _respond()
                        domain_reply = invoke_domain()
                        media_items = _collect_inline_media(
                            state["tool_results"], composite_extras.get("web_search")
                        )
                        if media_items and isinstance(domain_reply, dict) and not domain_reply.get("media"):
                            domain_reply = {**domain_reply, "media": media_items}
                        summary_content = domain_reply["content"]
                    else:
                        summary_content = _default_summary()
                    return _respond()

        # action == "run_skill": code-enforced deduplication & preconditions.
        if len(executed_skills) >= max_skills:
            summary_content = _default_summary()
            return _respond()

        if target not in executable_ids:
            if documents or courseware_id:
                partial_failure_note = "后续能力当前不可用，已保留完成的成果。"
                return _respond()
            raise HTTPException(403, "skill not permitted")

        step_attachments = effective_attachments_for_step(
            attachments, step_image_refs, authorized_history_images
        )

        if target == "edu.worksheet_review" and not step_attachments:
            if completed_steps:
                partial_failure_note = "批改作业需要上传作业照片，已先交付其他已完成内容。"
                summary_content = _default_summary()
                return _respond()
            first_failure = HTTPException(422, "请按顺序上传需要批改的作业页")
            raise first_failure

        intermediate_only = bool(pending_choice and pending_choice.intermediate_only and not requested_skills and not skill_hint)
        # Courseware uses a single revision slot and command per turn.
        if target == "edu.interactive_courseware" and target in executed_skills:
            return _respond()
        step_key = (target, sub_goal.strip(), tuple(step_attachments), intermediate_only)
        if step_key in dispatched:
            return _respond()
        active_id = state["active_skill"]["id"] if state["active_skill"] else None
        if active_id != target:
            return OrchestratorStep(action="load_skill", skill_id=target)

        selected_op = getattr(pending_choice, "artifact_operation", None)
        selected_target_id = (getattr(pending_choice, "target_artifact_id", None) or "").strip() or None
        dispatched.add(step_key)
        pending_choice = None

        if target in {"edu.worksheet_review", "edu.lesson_pack", "edu.creative_studio"}:
            kind = (
                "lesson_pack"
                if target == "edu.lesson_pack"
                else "creative_work"
                if target == "edu.creative_studio"
                else "grading_report"
            )
            resolved_target_id = None
            if selected_op == "revise":
                if selected_target_id:
                    resolved_target_id = selected_target_id
                elif active_artifact and active_artifact.get("artifact_type") == kind:
                    resolved_target_id = str(active_artifact.get("artifact_id") or "").strip() or None
            return OrchestratorStep(
                action="call_tool",
                tool_id="artifact.create_or_revise",
                tool_args={
                    "artifact_type": kind,
                    "skill_id": target,
                    "sub_goal": sub_goal,
                    "attachment_keys": step_attachments,
                    "tool_results": list(state["tool_results"]),
                    "intermediate_only": intermediate_only,
                    "target_artifact_id": resolved_target_id,
                },
            )

        if target == "edu.interactive_courseware":
            if create_courseware is not None or revise_courseware is not None:
                return OrchestratorStep(
                    action="call_tool",
                    tool_id="courseware.create_or_revise",
                    tool_args={
                        "artifact_type": "interactive_courseware",
                        "skill_id": target,
                        "sub_goal": sub_goal,
                        "attachment_keys": step_attachments,
                    },
                )
            recommend_courseware = True
            courseware_prompt = sub_goal
            executed_skills.append(target)
            completed_steps.append(
                {
                    "step": len(completed_steps) + 1,
                    "skill_id": target,
                    "status": "ready_to_generate",
                    "summary": {
                        "kind": "interactive_courseware",
                        "recommended": True,
                        "generation_status": "not_started",
                        "prompt": sub_goal[:240],
                    },
                }
            )
            if skill_hint or requested_skills or len(executed_skills) >= max_skills:
                summary_content = _default_summary()
                return _respond()
            # Ask planner in the next step whether additional skills remain or to finish.
            pending_choice = ws.choose_skill(
                content=message,
                keys=attachments,
                previous=previous,
                role=role,
                completed_steps=list(completed_steps),
                remaining_skill_budget=max_skills - len(executed_skills),
            )
            if _effective_action(pending_choice) == "finish":
                summary_content = pending_choice.answer or _default_summary()
                return _respond()
            next_target = pending_choice.skill
            if next_target == "general":
                summary_content = _default_summary()
                return _respond()
            return OrchestratorStep(action="load_skill", skill_id=next_target)

        if target == "edu.homework_tutoring":
            domain_reply = invoke_domain()
            if not domain_reply or not domain_reply.get("content"):
                raise ValueError("adult explanation produced no content")
            executed_skills.append(target)
            completed_steps.append({"step": len(completed_steps) + 1, "skill_id": target, "status": "completed"})
            summary_content = domain_reply["content"]
            return _respond()

        summary_content = _default_summary()
        return _respond()

    def bounded_plan(state):
        from app.infrastructure.ai.errors import ModelGatewayError, ModelTimeBudgetExceeded

        nonlocal partial_failure_note
        if grading_request:
            return _respond()
        if state["force_respond"]:
            partial_failure_note = "已达到本轮执行上限，剩余工作尚未完成。"
            return _respond() if documents or courseware_id else OrchestratorStep(
                action="respond", content=partial_failure_note
            )
        try:
            return planner(state)
        except (ModelGatewayError, ModelTimeBudgetExceeded):
            if not documents and not courseware_id:
                raise
            partial_failure_note = "已保留完成的成果，后续步骤暂时无法继续。"
            return _respond()

    def _honesty_gate(phase, candidate):
        if phase == "write":
            return True
        if grading_request:
            return candidate.artifact_id is None and candidate.content == summary_content
        if documents:
            return all(honest("respond", doc) for doc in documents)
        if domain_reply and domain_reply.get("delivery_status") == "not_completed":
            return candidate.artifact_id is None and candidate.content == partial_failure_note
        if courseware_id is not None or recommend_courseware:
            return candidate.artifact_id is None
        return False

    def _courseware_gate(phase, candidate):
        if phase == "write":
            return True
        return candidate.artifact_id is None

    def _tutoring_gate(phase, _candidate):
        if phase == "write":
            return True
        return domain_reply is not None and bool(domain_reply.get("content"))

    tools, skills = build_default_registries()
    executable_ids = _executable_ids(role, tools, skills)
    orchestrator = EduAgentOrchestrator(
        tool_registry=tools,
        skill_registry=skills,
        max_steps=12,
        gates=GateRunner(
            {
                "artifact.verification_honesty": _honesty_gate,
                "media.script_sandbox_prerun": _courseware_gate,
                "tutoring.answer_protection": _tutoring_gate,
                "ward.anti_ghostwriting": lambda _phase, _candidate: role != "ward",
            }
        ),
    )
    composite_extras: dict[str, Any] = {
        "artifact.create_or_revise": _artifact_command,
        "courseware.create_or_revise": _artifact_command,
        "attachment_keys": list(attachments),
    }
    run = orchestrator.run(
        ctx=ToolContext(
            actor_role=role,
            actor_id=owner,
            thread_id=thread_id,
            extras=composite_extras,
        ),
        message=message,
        attachments=attachments,
        planner=bounded_plan,
    )
    if isinstance(first_failure, PhotoUnavailable):
        last_tool = run.tool_results[-1] if run.tool_results else None
        if (
            run.status == "failed"
            and last_tool
            and last_tool.tool_id == "artifact.create_or_revise"
            and last_tool.error_code == "tool_timeout"
        ):
            # A command deadline can expire after the photo workflow has already
            # declined delivery. Return only its safe, domain-owned explanation.
            return CompositeTurnOutcome(
                reply=first_failure.reply(),
                summary_content=partial_failure_note,
                partial_failure_note=partial_failure_note,
            )
    elif first_failure is not None:
        raise first_failure
    if run.status != "completed":
        raise RuntimeError("adult composite turn did not pass its execution gates")
    return CompositeTurnOutcome(
        grading_request=grading_request,
        documents=tuple(documents),
        document_targets=tuple(document_targets),
        reply=domain_reply,
        recommend_courseware=recommend_courseware,
        courseware_prompt=courseware_prompt,
        courseware_id=courseware_id,
        courseware_revision_id=courseware_revision_id,
        summary_content=summary_content or run.content,
        completed_skills=tuple(executed_skills),
        partial_failure_note=partial_failure_note,
    )
