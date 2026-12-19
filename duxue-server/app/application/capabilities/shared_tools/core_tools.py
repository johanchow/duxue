"""Unified Tool composition root and default domain-backed ToolHandlers."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.agent_runtime.registry import SkillRegistry, ToolContext, ToolRegistry
from app.application.agent_entry.role_policy import ADULT_ROLES
from app.agent_runtime.tool_catalog import bootstrap_tools
from app.infrastructure.persistence.models import (
    ConversationThread,
    EduArtifact,
    GuardianWard,
    LearningEvent,
    Sprint,
)


def handle_study_get_focus_state(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if ctx.db is None:
        return {"in_sprint": False, "sprint_id": None, "topic": None}
    sprint = (
        ctx.db.query(Sprint)
        .filter_by(ward_id=ctx.actor_id, status="active")
        .first()
    )
    if sprint is None:
        return {"in_sprint": False, "sprint_id": None, "topic": None}
    return {"in_sprint": True, "sprint_id": sprint.id, "topic": sprint.topic}


def handle_ward_context_read_summary(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Strictly read-only summary for an explicitly bound Ward. Never writes to Memory."""
    ward_id = ctx.context_ward_id
    if args.get("ward_id", ward_id) != ward_id:
        raise PermissionError("ward differs from conversation context")
    if ctx.actor_role not in ADULT_ROLES or not (ward_id and ctx.db is not None and ctx.thread_id):
        raise PermissionError("bound ward_id is required")
    bound = ctx.db.query(ConversationThread.id).filter_by(
        id=ctx.thread_id, guardian_id=ctx.actor_id, context_ward_id=ward_id, deleted=False,
    ).first()
    if bound is None:
        raise PermissionError("conversation context no longer available")
    binding = (
        ctx.db.query(GuardianWard)
        .filter_by(guardian_id=ctx.actor_id, ward_id=str(ward_id))
        .first()
    )
    if binding is None:
        raise PermissionError("guardian is not bound to this ward")

    limit = max(1, min(int(args.get("limit", 5)), 20))
    events = (
        ctx.db.query(LearningEvent)
        .filter_by(ward_id=str(ward_id), visibility="guardian")
        .order_by(LearningEvent.occurred_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "ward_id": str(ward_id),
        "read_only": True,
        "recent_learning_events": [
            {
                "event_type": e.event_type,
                "source_type": e.source_type,
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
                "summary": (e.payload or {}).get("title") or (e.payload or {}).get("summary") or "",
            }
            for e in events
        ],
    }


def handle_math_compute(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    engine = ctx.extras.get("math_engine")
    if engine is not None:
        result = engine.execute(args)
        if hasattr(result, "model_dump"):
            return result.model_dump()
        return result

    from app.application.ports.math_engine import MathInput
    from app.bootstrap.math_engine import math_engine

    engine = math_engine()
    ctx.extras["math_engine"] = engine
    payload = dict(args)
    if "args" not in payload:
        op = payload.pop("op")
        symbols = payload.pop("symbols", [])
        assumptions = payload.pop("assumptions", [])
        image_ref = payload.pop("image_ref", None)
        step_ref = payload.pop("step_ref", None)
        math_input = MathInput(
            op=op,
            args=payload,
            symbols=symbols,
            assumptions=assumptions,
            image_ref=image_ref,
            step_ref=step_ref,
        )
    else:
        math_input = MathInput.model_validate(payload)
    result = engine.execute(math_input)
    return result.model_dump() if hasattr(result, "model_dump") else dict(result)


def handle_web_search(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    searcher = ctx.extras.get("web_search")
    if searcher is None:
        from app.infrastructure.ai.learning_search import LearningSearch

        searcher = LearningSearch()
        ctx.extras["web_search"] = searcher
    return searcher.search(args)


def handle_problem_solving_solve_and_verify(
    args: dict[str, Any], ctx: ToolContext
) -> dict[str, Any]:
    delegate = ctx.extras.get("problem_solving.solve_and_verify")
    if callable(delegate):
        return delegate(args, ctx)
    if ctx.actor_role not in ADULT_ROLES:
        raise PermissionError("problem_solving.solve_and_verify requires adult role")
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("求解题面 prompt 不能为空")
    from app.application.capabilities.workspace.education_workspace import verify

    answers = verify(prompt)
    return {
        "verified": bool(answers),
        "final_answers": dict(answers or {}),
        "prompt": prompt,
    }


def handle_artifact_get_view(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    delegate = ctx.extras.get("artifact.get_view")
    if callable(delegate):
        return delegate(args, ctx)
    if ctx.db is None:
        raise ValueError("artifact.get_view requires active database session")
    raw_id = str(args.get("artifact_id") or "").strip()
    if not raw_id:
        raise ValueError("artifact_id 不能为空")
    artifact_uuid = UUID(raw_id)
    version_no = args.get("version_no")
    if version_no is not None:
        version_no = int(version_no)

    from app.application.commands import artifact_workspace, workspace_documents

    row = (
        ctx.db.query(EduArtifact)
        .filter(
            EduArtifact.id == str(artifact_uuid),
            EduArtifact.owner_id == ctx.actor_id,
        )
        .one_or_none()
    )
    if row is None:
        raise LookupError("产物不存在或无访问权限")
    if row.artifact_type == "live_talk_report":
        from app.application.commands.live_talk import report_visible

        if not report_visible(ctx.db, ctx.actor_id, ctx.actor_role, ctx.thread_id, row):
            raise LookupError("产物不存在或无访问权限")
    if row.artifact_type in {"grading_report", "lesson_pack", "creative_work"}:
        owned_row = workspace_documents.owned(ctx.db, ctx.actor_id, artifact_uuid)
        return workspace_documents.view(ctx.db, owned_row, version_no=version_no)
    return artifact_workspace.view(ctx.db, row, version_no=version_no)


def handle_artifact_create_or_revise(
    args: dict[str, Any], ctx: ToolContext
) -> dict[str, Any]:
    delegate = ctx.extras.get("artifact.create_or_revise")
    if callable(delegate):
        return delegate(args, ctx)
    if ctx.db is None:
        raise ValueError("artifact.create_or_revise requires active database session")
    artifact_id = str(args.get("artifact_id") or "").strip()
    if artifact_id:
        from app.api.v1.artifacts import DocumentCommand
        from app.application.commands import workspace_documents

        command = DocumentCommand(
            action="revise",
            command_id=str(args.get("command_id") or f"tool-revise-{artifact_id}"),
            expected_revision=int(args.get("expected_revision") or 1),
            target=args.get("target"),
            material_refs=args.get("material_refs", []),
            instruction=str(args.get("instruction") or "").strip(),
        )
        return workspace_documents.change(
            ctx.db,
            ctx.actor_id,
            UUID(artifact_id),
            command,
            origin_thread=UUID(ctx.thread_id) if ctx.thread_id else None,
        )
    raise ValueError("新建产物请通过所属 Skill 编排或提供 artifact_id 与修订要求")


def handle_tutoring_run_homework_turn(
    args: dict[str, Any], ctx: ToolContext
) -> dict[str, Any]:
    delegate = ctx.extras.get("tutoring.run_homework_turn")
    if callable(delegate):
        return delegate(args, ctx)
    raise ValueError("tutoring.run_homework_turn requires session turn dispatcher context")


def build_default_registries() -> tuple[ToolRegistry, SkillRegistry]:
    from app.agent_specs.definitions import active_definitions
    from app.agent_runtime.skill_catalog import bootstrap_skills

    active = active_definitions()
    tool_declarations = getattr(active, "education_tools", None) or bootstrap_tools()
    tool_reg = ToolRegistry()
    for spec in tool_declarations.values():
        tool_reg.register_spec(spec)
    tool_reg.register_handler("agent.load_skill", lambda args, ctx: {"skill_id": args["skill_id"]})
    tool_reg.register_handler("study.get_focus_state", handle_study_get_focus_state)
    tool_reg.register_handler("ward_context.read_summary", handle_ward_context_read_summary)
    tool_reg.register_handler("math.compute", handle_math_compute)
    tool_reg.register_handler("web.search", handle_web_search)
    from app.application.capabilities.shared_tools.attachment_parser import handle_media_parse_attachment
    from app.application.capabilities.creative.audio_tools import handle_media_generate_audio
    from app.application.capabilities.creative.creative_tools import (
        handle_artifact_compile_export,
        handle_diagram_render_and_verify,
        handle_media_generate_image,
    )
    from app.application.capabilities.shared_tools.image_tools import (
        handle_image_annotate_overlay,
        handle_image_crop_region,
        handle_image_inspect_crop,
        handle_media_edit_image,
    )

    tool_reg.register_handler("diagram.render_and_verify", handle_diagram_render_and_verify)
    tool_reg.register_handler("artifact.compile_export", handle_artifact_compile_export)
    tool_reg.register_handler("media.generate_image", handle_media_generate_image)
    tool_reg.register_handler("media.generate_audio", handle_media_generate_audio)
    tool_reg.register_handler("media.edit_image", handle_media_edit_image)
    tool_reg.register_handler("media.parse_attachment", handle_media_parse_attachment)
    tool_reg.register_handler("image.inspect_crop", handle_image_inspect_crop)
    tool_reg.register_handler("image.crop_region", handle_image_crop_region)
    tool_reg.register_handler("image.annotate_overlay", handle_image_annotate_overlay)
    tool_reg.register_handler(
        "problem_solving.solve_and_verify", handle_problem_solving_solve_and_verify
    )
    tool_reg.register_handler(
        "tutoring.run_homework_turn", handle_tutoring_run_homework_turn
    )
    tool_reg.register_handler(
        "artifact.create_or_revise", handle_artifact_create_or_revise
    )
    tool_reg.register_handler("artifact.get_view", handle_artifact_get_view)
    tool_reg.validate_alignment()

    skill_reg = SkillRegistry()
    declarations = getattr(active, "education_skills", None) or bootstrap_skills()
    for spec in declarations.values():
        skill_reg.register_skill(spec)
    skill_reg.validate_against_tools(tool_reg)
    return tool_reg, skill_reg
