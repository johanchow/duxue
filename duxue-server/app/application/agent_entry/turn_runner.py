"""Assemble the planning loop once. A known command needs no planning turn."""

from fastapi import HTTPException

from app.agent_runtime.loop import EduAgentOrchestrator
from app.agent_runtime.registry import ToolContext, ToolExecutor
from app.application.agent_entry.role_policy import evaluate_role_policy
from app.application.gates.catalog import policy_runner
from app.application.tools.registry import (
    build_default_registries,
)


class TurnRunner:
    def __init__(self, ctx: ToolContext):
        self.ctx = ctx
        self.tools, self.skills = build_default_registries()

    def main_step(
        self,
        state,
        *,
        message,
        attachments,
        previous,
        locked_skill=None,
        completed_steps=None,
        remaining_skill_budget=None,
    ):
        """Use one authorized image set for the model and its read tools."""
        from app.application.agent_entry.turn_reads import _read_observations
        from app.application.services.workspace import education_workspace as ws

        if "source_images" not in self.ctx.extras:
            self.ctx.extras["source_images"] = ws._load_turn_images(self.ctx.actor_id, attachments)
        images = self.ctx.extras["source_images"]
        observations = None
        if not completed_steps and state is not None:
            observations, images = _read_observations(state, images)
        return ws.run_main_step(
            content=message,
            keys=attachments,
            previous=previous,
            role=self.ctx.actor_role,
            owner=self.ctx.actor_id,
            preloaded_images=images,
            tool_results=observations,
            locked_skill=locked_skill,
            completed_steps=completed_steps,
            remaining_skill_budget=remaining_skill_budget,
            retrieval_context=self.ctx.extras.get("retrieval_context"),
        )

    def executable_ids(self):
        from app.application.services.workspace.education_workspace import (
            executable_catalog,
            planner_allowed_skills,
        )

        return {
            item["id"]
            for item in executable_catalog(
                evaluate_role_policy(role=self.ctx.actor_role),
                planner_allowed_skills(),
                registries=(self.tools, self.skills),
            )
        }

    def run(self, *, planner, gates, message, attachments, max_steps=8, max_gate_repairs=2, budget=None):
        engine = EduAgentOrchestrator(
            tool_registry=self.tools,
            skill_registry=self.skills,
            gates=policy_runner(gates),
            max_steps=max_steps,
            max_gate_repairs=max_gate_repairs,
        )
        return engine.run(
            ctx=self.ctx, message=message, attachments=attachments, planner=planner, budget=budget
        )


def execute_skill_command(*, role, owner, thread_id, skill, tool, arguments, invoke, gates):
    """Execute one server-selected write, with no retry even on a late result."""
    result = failure = None

    def command(_args, _context):
        nonlocal result, failure
        try:
            result = invoke()
        except Exception as error:
            failure = error
            raise
        return {"completed": True}

    ctx = ToolContext(actor_role=role, actor_id=owner, thread_id=thread_id, extras={tool: command})
    turn = TurnRunner(ctx)
    if skill not in turn.executable_ids():
        raise HTTPException(403, "skill not permitted")
    bound = turn.skills.get(skill)
    spec = turn.tools.get_spec(tool)
    policy = evaluate_role_policy(role=role)
    if (
        not bound
        or not spec
        or spec.access != "command"
        or tool not in bound.tools
        or tool not in policy.all_permitted_tools
        or role not in spec.allowed_roles
    ):
        raise HTTPException(403, "command not permitted")
    required = set(bound.required_gates) | policy.mandatory_gates
    checks = policy_runner(gates)
    if not checks.allows(required, phase="write", candidate=None):
        raise RuntimeError("skill write denied")
    outcome = ToolExecutor(turn.tools).execute(
        tool_id=tool, args=arguments, ctx=ctx, policy=policy, active_tools=frozenset({tool})
    )
    if failure is not None:
        raise failure
    if outcome.status != "ok" or result is None:
        raise RuntimeError("skill command failed")
    if not checks.allows(required, phase="respond", candidate=result):
        raise RuntimeError("skill delivery denied")
    return result
