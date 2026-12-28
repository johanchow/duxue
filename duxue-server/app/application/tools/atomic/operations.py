"""Atomic read and document operations."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import ConfigDict
from typing_extensions import Required, TypedDict

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool
from app.application.agent_entry.role_policy import ADULT_ROLES
from app.application.ports.math_engine import MathSymbol


class StudyGetFocusStateArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")


@tool(
    "study.get_focus_state",
    domain="study",
    description="只读查询 Ward 当前是否存在活跃 Sprint 专注挑战。",
    timeout_ms=2000,
    roles=("ward",),
)
def handle_study_get_focus_state(
    args: StudyGetFocusStateArgs, ctx: ToolContext
) -> dict[str, Any]:
    if ctx.db is None:
        return {"in_sprint": False, "sprint_id": None, "topic": None}
    from app.infrastructure.persistence.models import Sprint

    sprint = (
        ctx.db.query(Sprint).filter_by(ward_id=ctx.actor_id, status="active").first()
    )
    if sprint is None:
        return {"in_sprint": False, "sprint_id": None, "topic": None}
    return {"in_sprint": True, "sprint_id": sprint.id, "topic": sprint.topic}


class WardContextReadSummaryArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    ward_id: str
    limit: int
    subject: str
    grade: int
    edition: str


@tool(
    "ward_context.read_summary",
    domain="memory",
    description="显式受权只读已绑定学生的记忆目录、学科覆盖率与诊断假设摘要（零写入）。",
    timeout_ms=3000,
    roles=("teacher", "coach", "guardian"),
)
def handle_ward_context_read_summary(
    args: WardContextReadSummaryArgs, ctx: ToolContext
) -> dict[str, Any]:
    """Strictly read-only summary + optional subject diagnosis for an explicitly bound Ward."""
    from app.application.queries.memory_v3 import MemoryV3QueryService
    from app.infrastructure.persistence.models import (
        ConversationThread,
        GuardianWard,
        LearningEvent,
    )

    ward_id = ctx.context_ward_id
    if args.get("ward_id", ward_id) != ward_id:
        raise PermissionError("ward differs from conversation context")
    if ctx.actor_role not in ADULT_ROLES or not (
        ward_id and ctx.db is not None and ctx.thread_id
    ):
        raise PermissionError("bound ward_id is required")
    bound = (
        ctx.db.query(ConversationThread.id)
        .filter_by(
            id=ctx.thread_id,
            guardian_id=ctx.actor_id,
            context_ward_id=ward_id,
            deleted=False,
        )
        .first()
    )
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
    v3 = MemoryV3QueryService(ctx.db)
    wiki_index = v3.read_wiki_index(
        actor_id=str(ctx.actor_id),
        actor_role=ctx.actor_role,  # type: ignore[arg-type]
        ward_id=str(ward_id),
    )
    result: dict[str, Any] = {
        "ward_id": str(ward_id),
        "read_only": True,
        "wiki_index": wiki_index,
        "recent_learning_events": [
            {
                "event_type": e.event_type,
                "source_type": e.source_type,
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
                "summary": (e.payload or {}).get("title")
                or (e.payload or {}).get("summary")
                or "",
            }
            for e in events
        ],
    }
    subject = args.get("subject")
    if subject:
        result["diagnosis"] = v3.diagnose_subject(
            actor_id=str(ctx.actor_id),
            actor_role=ctx.actor_role,  # type: ignore[arg-type]
            ward_id=str(ward_id),
            subject=str(subject),
            grade=args.get("grade"),
            edition=args.get("edition"),
        )
    return result


def _resolve_memory_target_ward(ctx: ToolContext) -> str:
    if ctx.db is None:
        raise PermissionError("database session required for memory access")
    if ctx.actor_role == "ward":
        return str(ctx.actor_id)
    if ctx.actor_role in ADULT_ROLES and ctx.context_ward_id:
        return str(ctx.context_ward_id)
    raise PermissionError("bound ward_id is required for adult memory access")


class MemoryOpenPagesArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    paths: Required[list[str]]
    token_budget: int


@tool(
    "memory.open_pages",
    domain="memory",
    description="按需翻阅学生 Knowledge Wiki 的指定页面（如学科总览、具体知识点页或教学 Playbook；只读且自动抑制失效内容）。",
    timeout_ms=2500,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_memory_open_pages(
    args: MemoryOpenPagesArgs, ctx: ToolContext
) -> dict[str, Any]:
    from app.application.queries.memory_v3 import MemoryV3QueryService

    ward_id = _resolve_memory_target_ward(ctx)
    paths = [str(p).strip() for p in (args.get("paths") or []) if str(p).strip()][:6]
    budget = max(256, min(int(args.get("token_budget", 1600)), 6000))
    return MemoryV3QueryService(ctx.db).open_wiki_pages(
        actor_id=str(ctx.actor_id),
        actor_role=ctx.actor_role,  # type: ignore[arg-type]
        ward_id=ward_id,
        paths=paths,
        token_budget=budget,
    )


class MemoryQueryTopicArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    topic: Required[str]
    subject: str
    include_evidence: bool
    include_trajectory: bool
    limit: int


@tool(
    "memory.query_topic",
    domain="memory",
    description="按主题或学习目标直查结构化客观表现、全量 L1 观测证据与跨月进步轨迹（只读）。",
    timeout_ms=3000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_memory_query_topic(
    args: MemoryQueryTopicArgs, ctx: ToolContext
) -> dict[str, Any]:
    from app.application.queries.memory_v3 import MemoryV3QueryService

    ward_id = _resolve_memory_target_ward(ctx)
    v3 = MemoryV3QueryService(ctx.db)
    res = v3.query_topic_with_evidence(
        actor_id=str(ctx.actor_id),
        actor_role=ctx.actor_role,  # type: ignore[arg-type]
        ward_id=ward_id,
        topic_or_query=str(args["topic"]),
        subject=args.get("subject"),
        include_evidence=bool(args.get("include_evidence", True)),
        limit=max(1, min(int(args.get("limit", 20)), 100)),
    )
    if args.get("include_trajectory") and res["matched_objectives"]:
        res["trajectory"] = v3.get_learning_trajectory(
            actor_id=str(ctx.actor_id),
            actor_role=ctx.actor_role,  # type: ignore[arg-type]
            ward_id=ward_id,
            objective_ids=res["matched_objectives"],
        )
    return res


class MathComputeArgs(TypedDict, total=False):
    op: Required[str]
    expression: str
    args: dict[str, Any]
    symbols: list[MathSymbol]
    assumptions: list[str]
    image_ref: str | None
    step_ref: str | None


@tool(
    "math.compute",
    domain="problem_solving",
    description="执行确定性数学/理化符号计算与等价性核验。",
    timeout_ms=10000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_math_compute(args: MathComputeArgs, ctx: ToolContext) -> dict[str, Any]:
    from app.application.ports.math_engine import MathInput
    from app.bootstrap.math_engine import math_engine

    engine = ctx.extras.get("math_engine")
    if engine is None:
        engine = ctx.extras["math_engine"] = math_engine()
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


class ArtifactGetViewArgs(TypedDict, total=False):
    artifact_id: Required[str]
    version_no: int | None


@tool(
    "artifact.get_view",
    domain="artifact_workspace",
    description="只读查询当前产物的版本块视图。",
    timeout_ms=5000,
    roles=("teacher", "coach", "guardian", "ward"),
)
def handle_artifact_get_view(
    args: ArtifactGetViewArgs, ctx: ToolContext
) -> dict[str, Any]:
    from app.infrastructure.persistence.models import EduArtifact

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


class ArtifactCreateOrReviseArgs(TypedDict, total=False):
    artifact_type: str
    artifact_id: str
    skill_id: str
    sub_goal: str | None
    attachment_keys: list[str]
    target_artifact_id: str | None
    intermediate_only: bool
    tool_results: list[Any]
    command_id: str
    expected_revision: int
    target: dict[str, Any] | None
    material_refs: list[dict[str, Any]]
    instruction: str


@tool(
    "artifact.create_or_revise",
    domain="artifact_workspace",
    description="创建或局部修订多形态可版本化教育产物（EduArtifact）。",
    timeout_ms=200000,
    roles=("teacher", "coach", "guardian", "ward"),
    access="command",
)
def handle_artifact_create_or_revise(
    args: ArtifactCreateOrReviseArgs, ctx: ToolContext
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
