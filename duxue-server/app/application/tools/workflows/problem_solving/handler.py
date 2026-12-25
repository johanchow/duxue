from __future__ import annotations

from typing import Any

from app.agent_runtime.registry import ToolContext
from app.application.agent_entry.role_policy import ADULT_ROLES


def handle_problem_solving_solve_and_verify(
    args: dict[str, Any], ctx: ToolContext
) -> dict[str, Any]:
    delegate = ctx.extras.get("problem.solve_and_verify")
    if callable(delegate):
        return delegate(args, ctx)
    if ctx.actor_role not in ADULT_ROLES:
        raise PermissionError("problem.solve_and_verify requires adult role")
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("求解题面 prompt 不能为空")
    from app.application.tools.workflows.problem_solving.verification import verify

    answers = verify(prompt)
    return {
        "verified": bool(answers),
        "final_answers": dict(answers or {}),
        "prompt": prompt,
    }
