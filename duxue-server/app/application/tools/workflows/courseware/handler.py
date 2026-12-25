from __future__ import annotations

from typing import Any

from app.agent_runtime.registry import ToolContext


def handle_courseware(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    delegate = ctx.extras.get("courseware.create_or_revise")
    if not callable(delegate) or args.get("artifact_type") != "interactive_courseware":
        raise PermissionError("courseware requires a scoped workspace command")
    return delegate(args, ctx)
