from __future__ import annotations

from typing import Any

from typing_extensions import TypedDict

from app.agent_runtime.registry import ToolContext
from app.agent_runtime.tool_definition import tool
from app.application.agent_entry.role_policy import ADULT_ROLES


class ProblemSolveAndVerifyArgs(TypedDict, total=False):
    prompt: str


@tool(
    "problem.solve_and_verify",
    domain="problem_solving",
    description="调用多路求解与确定性核验内核，用于单题求解、批改核验与出题自验。",
    timeout_ms=60000,
    roles=("teacher", "coach", "guardian"),
)
def handle_problem_solving_solve_and_verify(
    args: ProblemSolveAndVerifyArgs, ctx: ToolContext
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
