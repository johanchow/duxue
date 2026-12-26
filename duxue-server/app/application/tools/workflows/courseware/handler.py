from __future__ import annotations

from typing import Any, Literal

from typing_extensions import Required, TypedDict

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool


class CoursewareCreateOrReviseArgs(TypedDict, total=False):
    artifact_type: Required[Literal["interactive_courseware"]]
    skill_id: str
    sub_goal: str | None
    attachment_keys: list[str]
    action: str


@tool(
    "courseware.create_or_revise",
    domain="artifact_workspace",
    description="创建或修订互动课件，执行沙箱检查与内容核验。",
    timeout_ms=200000,
    roles=("teacher", "coach", "guardian", "ward"),
    access="command",
)
def handle_courseware(
    args: CoursewareCreateOrReviseArgs, ctx: ToolContext
) -> dict[str, Any]:
    delegate = ctx.extras.get("courseware.create_or_revise")
    if not callable(delegate) or args.get("artifact_type") != "interactive_courseware":
        raise PermissionError("courseware requires a scoped workspace command")
    return delegate(args, ctx)
