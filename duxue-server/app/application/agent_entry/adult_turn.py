"""Plan adult workspace requests and deliver the authorized results."""

from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from app.agent_runtime.loop import OrchestratorStep
from app.agent_runtime.primitives import GateVerdict
from app.agent_runtime.registry import ToolContext
from app.agent_specs.release_runtime import configured_call
from app.application.agent_entry.turn_reads import (
    _collect_inline_media,
    _read_step,
    _strip_internal_photo_refs,
)
from app.application.agent_entry.turn_runner import TurnRunner
from app.infrastructure.ai.native_tools import ReadBatch

MAX_SKILLS_PER_TURN = 3
_COURSEWARE_ACTION_TEXT = "打开课件编辑器，生成并核验这份交互课件。"
_COURSEWARE_STARTED_TEXT = "已开始制作交互课件，完成后会自动展示。"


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


def adult_reply(*, role, owner, thread_id, skill, invoke):
    """A preselected handoff needs either a domain reply or a fixed editor link."""
    from app.application.agent_entry.role_policy import ADULT_ROLES
    from app.application.gates.catalog import policy_runner

    if role not in ADULT_ROLES:
        raise ValueError("adult identity required")
    if skill in {"edu.homework_tutoring", "general"}:
        reply = invoke()
        if not reply or not reply.get("content"):
            raise ValueError("adult explanation produced no content")
        return reply
    if skill != "edu.interactive_courseware":
        raise ValueError("unsupported adult reply skill")
    runner = TurnRunner(ToolContext(actor_role=role, actor_id=owner, thread_id=thread_id))
    if skill not in runner.executable_ids():
        raise HTTPException(403, "skill not permitted")

    def editor_link_only(phase, candidate):
        return phase == "respond" and candidate == {
            "content": _COURSEWARE_ACTION_TEXT,
            "recommend_courseware": True,
        }

    reply = {"content": _COURSEWARE_ACTION_TEXT, "recommend_courseware": True}
    gate = policy_runner(
        {"artifact.verification_honesty": editor_link_only, "media.script_sandbox_prerun": editor_link_only}
    )
    if not gate.allows(runner.skills.get(skill).required_gates, phase="respond", candidate=reply):
        raise RuntimeError("editor link denied")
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
    runner_factory=TurnRunner,
    propose_task=None,
) -> CompositeTurnOutcome:
    """Two-tier bounded composite loop: LLM chooses next skill or finish; code enforces ceilings."""
    from app.application.agent_entry.handoff_context import (
        effective_attachments_for_step,
    )

    if materials and materials.texts:
        previous = {**(previous or {}), "selected_materials": materials.texts}
    from app.application.agent_entry.role_policy import ADULT_ROLES
    from app.application.commands.workspace_documents import honest
    from app.application.services.workspace import education_workspace as ws

    if role not in ADULT_ROLES:
        raise ValueError("adult identity required")

    from app.application.services.creative.creative_photos import PhotoUnavailable
    from app.application.services.workspace.turn_artifacts import TurnArtifacts

    products = TurnArtifacts(
        previous=previous,
        message=message,
        materials=materials,
        attachments=attachments,
        create_courseware=create_courseware,
        revise_courseware=revise_courseware,
        active_artifact=active_artifact,
        requested_skills=requested_skills,
        command_scope=command_scope,
        allow_batch_grading=allow_batch_grading,
        owner=owner,
    )
    dispatched: set[tuple[str, str, tuple[str, ...], bool]] = set()
    pending_choice = initial_choice
    in_general_mode = False
    search_count = 0
    resolved_handoffs: dict[str, tuple[str, list[str]]] = {}
    from app.infrastructure.net.retrieval_context import RetrievalContext

    retrieval_ctx = RetrievalContext(tier="adult_deep")

    def _resolve_locked_handoff(target_skill: str) -> tuple[str, list[str]]:
        if target_skill in resolved_handoffs:
            return resolved_handoffs[target_skill]
        if not previous or (materials and (materials.texts or materials.keys)):
            resolved_handoffs[target_skill] = (message, [])
            return message, []
        try:
            if ws.has_main_agent():
                resolved = runner.main_step(
                    None,
                    message=message,
                    attachments=attachments,
                    previous=previous,
                    locked_skill=target_skill,
                    completed_steps=list(products.completed_steps) if products.completed_steps else None,
                )
            else:
                resolved = ws.choose_skill(
                    content=message,
                    keys=attachments,
                    previous=previous,
                    role=role,
                    locked_skill=target_skill,
                    completed_steps=list(products.completed_steps) if products.completed_steps else None,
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
        if products.completed_steps:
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
        parts.extend(ws.delivery_summary(doc) for doc in products.documents)
        if products.courseware_id:
            parts.append(_COURSEWARE_STARTED_TEXT)
        elif products.recommend_courseware:
            parts.append(_COURSEWARE_ACTION_TEXT)
        if products.partial_failure_note:
            parts.append(products.partial_failure_note)
        return "\n".join(parts) if parts else _COURSEWARE_ACTION_TEXT

    def _respond():
        if (
            not products.partial_failure_note
            and products.completed_steps
            and all(step.get("intermediate_only") for step in products.completed_steps)
        ):
            raise HTTPException(422, "已完成中间步骤，最终交付物尚未生成")
        if products.documents or products.recommend_courseware or products.courseware_id:
            # Build delivery text from the artifacts that passed the domain gate.
            products.summary_content = _default_summary()
            if products.documents and pending_choice and pending_choice.finish_reason == "precondition_unmet":
                products.summary_content += "\n后续任务的触发条件未满足。"
        return OrchestratorStep(action="respond", content=products.summary_content)

    def _finish_answer(state, answer):
        media = _collect_inline_media(state["tool_results"], composite_extras.get("web_search"))
        if products.documents or products.recommend_courseware or products.courseware_id:
            return _respond()
        if answer or media:
            text = answer or "已为你找到以下相关媒体资料，供参考："
            if media:
                text = _strip_internal_photo_refs(text) or "已为你找到以下相关图片，供参考："
            if retrieval_ctx.budget.search_used > 0 and "http://" not in text and "https://" not in text:
                top_sources = [
                    rec
                    for rec in sorted(
                        retrieval_ctx.all_sources(),
                        key=lambda r: (r.fetched, r.extractability == "full_text", r.total_chars),
                        reverse=True,
                    )
                    if rec.url and rec.title
                ][:8]
                if top_sources:
                    refs_md = "\n".join(
                        f"- [{rec.title}]({rec.url})"
                        + (f"（{rec.published_time[:10]}）" if rec.published_time else "")
                        for rec in top_sources
                    )
                    text = f"{text.rstrip()}\n\n### 参考来源\n{refs_md}"
            products.domain_reply = {"content": text, "act": "answer"}
            if media:
                products.domain_reply["media"] = media
        elif products.domain_reply is None:
            products.domain_reply = invoke_domain()
        products.summary_content = products.domain_reply["content"]
        return _respond()

    def _general_step(state):
        nonlocal search_count
        generation = ws.run_general_step(
            content=message,
            keys=attachments,
            previous=previous,
            role=role,
            owner=owner,
            tool_results=state["tool_results"],
        )
        if generation.action == "call_read_tool" and search_count < 2:
            read = _read_step(generation)
            if read:
                search_count += 1
                return read
        return _finish_answer(state, generation.answer)

    def planner(state):
        nonlocal pending_choice, in_general_mode, search_count

        if products.partial_failure_note is not None:
            products.summary_content = _default_summary()
            return _respond()

        if "edu.homework_tutoring" in products.executed_skills and products.domain_reply is not None:
            products.summary_content = products.domain_reply["content"]
            return _respond()

        if in_general_mode:
            return _general_step(state)

        step_image_refs: list[str] = []
        if requested_skills:
            if len(products.completed_steps) >= len(requested_skills):
                products.summary_content = _default_summary()
                return _respond()
            target = requested_skills[len(products.completed_steps)]
            sub_goal, step_image_refs = _resolve_locked_handoff(target)
            if target == "edu.interactive_courseware":
                # Carry only checked corrections from this turn into the teaching handoff.
                corrections = [
                    item["stem"]
                    for step in products.completed_steps
                    for item in step["summary"].get("wrong_items", [])
                ]
                if corrections:
                    sub_goal = sub_goal[:1200] + "\n已核验的错题：\n" + "\n".join(corrections)[:1100]
            action = "run_skill"
        elif skill_hint:
            if products.completed_steps:
                products.summary_content = (
                    products.domain_reply["content"]
                    if products.domain_reply is not None
                    else (
                        ws.delivery_summary(products.documents[0])
                        if len(products.documents) == 1
                        and not products.recommend_courseware
                        and not products.courseware_id
                        else _default_summary()
                    )
                )
                return _respond()
            target = skill_hint
            sub_goal, step_image_refs = _resolve_locked_handoff(target)
            action = "run_skill"
        else:
            if ws.has_main_agent() and pending_choice is None:
                if len(products.executed_skills) >= max_skills:
                    products.summary_content = _default_summary()
                    return _respond()
                main_step = runner.main_step(
                    state,
                    message=message,
                    attachments=attachments,
                    previous=previous,
                    completed_steps=list(products.completed_steps) or None,
                    remaining_skill_budget=max_skills - len(products.executed_skills)
                    if products.completed_steps
                    else None,
                )
                if isinstance(main_step, ReadBatch):
                    search_count += 1
                    return OrchestratorStep(action="call_tool", calls=main_step.calls)
                if main_step.action == "propose_task":
                    if not propose_task or products.completed_steps:
                        return _finish_answer(state, "请在成人任务入口单独提交委托。")
                    preview = propose_task()
                    products.domain_reply = {"content": preview["content"], "task_proposal": preview}
                    products.summary_content = preview["content"]
                    return _respond()
                if main_step.action == "call_read_tool" and retrieval_ctx.budget.has_read_budget():
                    read = _read_step(main_step)
                    if read:
                        search_count += 1
                        return read

                if main_step.action == "respond" or not main_step.skill:
                    return _finish_answer(state, main_step.answer)

                pending_choice = main_step
                action = "run_skill"
                target = main_step.skill
                sub_goal = main_step.sub_goal or message
                step_image_refs = list(main_step.source_image_refs or ())
            else:
                if pending_choice is None:
                    if len(products.executed_skills) >= max_skills:
                        products.summary_content = _default_summary()
                        return _respond()
                    planner_kwargs: dict[str, Any] = {
                        "content": message,
                        "keys": attachments,
                        "previous": previous,
                        "role": role,
                        "tool_results": state["tool_results"] if not products.completed_steps else None,
                    }
                    if products.completed_steps:
                        planner_kwargs["completed_steps"] = list(products.completed_steps)
                        planner_kwargs["remaining_skill_budget"] = max_skills - len(products.executed_skills)
                    pending_choice = ws.choose_skill(**planner_kwargs)

                action = _effective_action(pending_choice)
                target = pending_choice.skill
                sub_goal = pending_choice.sub_goal or message
                step_image_refs = list(getattr(pending_choice, "source_image_refs", None) or ())

                if action in {"finish", "respond"}:
                    return _finish_answer(state, pending_choice.answer)

                if action == "call_read_tool" and search_count < 2:
                    read = _read_step(pending_choice)
                    if read:
                        search_count += 1
                        pending_choice = None
                        return read

                if action == "general_reply" or target == "general":
                    if not products.completed_steps:
                        if ws.has_general_agent():
                            in_general_mode = True
                            return _general_step(state)
                        products.domain_reply = invoke_domain()
                        media_items = _collect_inline_media(
                            state["tool_results"], composite_extras.get("web_search")
                        )
                        if (
                            media_items
                            and isinstance(products.domain_reply, dict)
                            and not products.domain_reply.get("media")
                        ):
                            products.domain_reply = {**products.domain_reply, "media": media_items}
                        products.summary_content = products.domain_reply["content"]
                    else:
                        products.summary_content = _default_summary()
                    return _respond()

        # action == "run_skill": code-enforced deduplication & preconditions.
        if len(products.executed_skills) >= max_skills:
            products.summary_content = _default_summary()
            return _respond()

        if target not in executable_ids:
            if products.documents or products.courseware_id:
                products.partial_failure_note = "后续能力当前不可用，已保留完成的成果。"
                return _respond()
            raise HTTPException(403, "skill not permitted")

        step_attachments = effective_attachments_for_step(
            attachments, step_image_refs, authorized_history_images
        )

        if target == "edu.worksheet_review" and not step_attachments:
            if products.completed_steps:
                products.partial_failure_note = "批改作业需要上传作业照片，已先交付其他已完成内容。"
                products.summary_content = _default_summary()
                return _respond()
            products.first_failure = HTTPException(422, "请按顺序上传需要批改的作业页")
            raise products.first_failure

        intermediate_only = bool(
            pending_choice and pending_choice.intermediate_only and not requested_skills and not skill_hint
        )
        # Courseware uses a single revision slot and command per turn.
        if target == "edu.interactive_courseware" and target in products.executed_skills:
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
            products.recommend_courseware = True
            products.courseware_prompt = sub_goal
            products.executed_skills.append(target)
            products.completed_steps.append(
                {
                    "step": len(products.completed_steps) + 1,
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
            if skill_hint or requested_skills or len(products.executed_skills) >= max_skills:
                products.summary_content = _default_summary()
                return _respond()
            # Ask planner in the next step whether additional skills remain or to finish.
            pending_choice = ws.choose_skill(
                content=message,
                keys=attachments,
                previous=previous,
                role=role,
                completed_steps=list(products.completed_steps),
                remaining_skill_budget=max_skills - len(products.executed_skills),
            )
            if _effective_action(pending_choice) == "finish":
                products.summary_content = pending_choice.answer or _default_summary()
                return _respond()
            next_target = pending_choice.skill
            if next_target == "general":
                products.summary_content = _default_summary()
                return _respond()
            return OrchestratorStep(action="load_skill", skill_id=next_target)

        if target == "edu.homework_tutoring":
            products.domain_reply = invoke_domain()
            if not products.domain_reply or not products.domain_reply.get("content"):
                raise ValueError("adult explanation produced no content")
            products.executed_skills.append(target)
            products.completed_steps.append(
                {"step": len(products.completed_steps) + 1, "skill_id": target, "status": "completed"}
            )
            products.summary_content = products.domain_reply["content"]
            return _respond()

        products.summary_content = _default_summary()
        return _respond()

    def bounded_plan(state):
        from app.infrastructure.ai.errors import (
            ModelGatewayError,
            ModelTimeBudgetExceeded,
        )

        if products.grading_request:
            return _respond()
        if state["force_respond"]:
            products.partial_failure_note = "已达到本轮执行上限，剩余工作尚未完成。"
            return (
                _respond()
                if products.documents or products.courseware_id
                else OrchestratorStep(action="respond", content=products.partial_failure_note)
            )
        try:
            return planner(state)
        except (ModelGatewayError, ModelTimeBudgetExceeded):
            if not products.documents and not products.courseware_id:
                raise
            products.partial_failure_note = "已保留完成的成果，后续步骤暂时无法继续。"
            return _respond()

    def _bound_command(candidate):
        # A write can start the domain operation. It cannot certify its result.
        bound = candidate.tool_id in {"artifact.create_or_revise", "courseware.create_or_revise"} and callable(
            composite_extras.get(candidate.tool_id)
        )
        return GateVerdict(
            verdict="allow" if bound else "deny",
            reason_code="command_bound" if bound else "unbound_command",
        )

    def _honesty_gate(phase, candidate):
        if phase == "write":
            return _bound_command(candidate)
        if products.grading_request:
            return candidate.artifact_id is None and candidate.content == products.summary_content
        if products.documents:
            return all(honest("respond", doc) for doc in products.documents)
        if products.domain_reply and products.domain_reply.get("delivery_status") == "not_completed":
            return candidate.artifact_id is None and candidate.content == products.partial_failure_note
        if products.courseware_id is not None or products.recommend_courseware:
            return candidate.artifact_id is None
        return False

    def _courseware_gate(phase, candidate):
        if phase == "write":
            return _bound_command(candidate)
        if candidate.artifact_id is not None:
            return False
        return GateVerdict(verdict="allow", reason_code="no_inline_courseware")

    def _tutoring_gate(phase, candidate):
        if phase == "write":
            return _bound_command(candidate)
        return products.domain_reply is not None and bool(products.domain_reply.get("content"))

    composite_extras = {
        "artifact.create_or_revise": products.execute,
        "courseware.create_or_revise": products.execute,
        "attachment_keys": list(attachments),
        "retrieval_context": retrieval_ctx,
    }
    runner = runner_factory(
        ToolContext(actor_role=role, actor_id=owner, thread_id=thread_id, extras=composite_extras)
    )
    executable_ids = runner.executable_ids()
    run = runner.run(
        planner=bounded_plan,
        message=message,
        attachments=attachments,
        max_steps=retrieval_ctx.budget.max_steps,
        gates={
            "artifact.verification_honesty": _honesty_gate,
            "media.script_sandbox_prerun": _courseware_gate,
            "tutoring.answer_protection": _tutoring_gate,
            "ward.anti_ghostwriting": lambda _phase, _candidate: role != "ward",
        },
    )
    if isinstance(products.first_failure, PhotoUnavailable):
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
                reply=products.first_failure.reply(),
                summary_content=products.partial_failure_note,
                partial_failure_note=products.partial_failure_note,
            )
    elif products.first_failure is not None:
        raise products.first_failure
    if run.status != "completed":
        raise RuntimeError("adult composite turn did not pass its execution gates")
    return CompositeTurnOutcome(
        grading_request=products.grading_request,
        documents=tuple(products.documents),
        document_targets=tuple(products.document_targets),
        reply=products.domain_reply,
        recommend_courseware=products.recommend_courseware,
        courseware_prompt=products.courseware_prompt,
        courseware_id=products.courseware_id,
        courseware_revision_id=products.courseware_revision_id,
        summary_content=products.summary_content or run.content,
        completed_skills=tuple(products.executed_skills),
        partial_failure_note=products.partial_failure_note,
    )


@configured_call
def prepare_adult_document(*, owner, content, keys, skill, previous, thread_id, role, source_images=None):
    """Direct single-document request with a server-selected skill."""
    if skill not in {"edu.lesson_pack", "edu.worksheet_review", "edu.creative_studio"}:
        return None
    from app.application.agent_entry.turn_runner import execute_skill_command
    from app.application.commands.workspace_documents import honest
    from app.application.services.workspace.education_workspace import (
        build_document,
    )

    kind = (
        "lesson_pack"
        if skill == "edu.lesson_pack"
        else "creative_work"
        if skill == "edu.creative_studio"
        else "grading_report"
    )
    if kind == "grading_report" and not keys:
        raise HTTPException(422, "请按顺序上传需要批改的作业页")
    return execute_skill_command(
        role=role,
        owner=owner,
        thread_id=thread_id,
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
    )
