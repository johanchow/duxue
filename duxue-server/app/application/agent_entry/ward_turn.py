"""Student planning, read tools and protected handoff."""

from dataclasses import dataclass
from typing import Any

from app.agent_runtime.budget import TurnBudget
from app.agent_runtime.loop import OrchestratorStep
from app.agent_runtime.registry import ToolContext
from app.application.agent_entry.turn_reads import (
    _read_step,
    _strip_internal_photo_refs,
)
from app.application.agent_entry.turn_runner import TurnRunner
from app.application.tools.atomic.search import WARD_VIDEO_NOTICE
from app.infrastructure.ai.native_tools import ReadBatch


@dataclass
class WardReadResults:
    """Only server-resolved tool results, kept outside the model and transcript."""

    reviewed_page: str | None = None
    worksheet_counts: list[int | None] | None = None
    worksheet: dict | None = None
    cropped: bool = False
    searcher: Any = None
    photo_ref: str | None = None


def plan_ward_turn(*, owner, content, keys, previous, preloaded_images, locked_skill=None, reads=None, runner_factory=TurnRunner):
    """Only read tools may run during routing. The coordinator owns all writes."""
    from app.agent_specs.education_workspace import MainAgentStep
    from app.application.services.workspace.education_workspace import (
        WorksheetSubmissionUnavailable,
    )

    runner = runner_factory(
        ToolContext(actor_id=owner, actor_role="ward", extras={"source_images": preloaded_images})
    )
    calls = []
    choice = None
    page = None
    from app.application.services.tutoring.worksheet_delivery import (
        VISUAL_REVIEW_SECONDS,
    )

    reserve = VISUAL_REVIEW_SECONDS if len(preloaded_images) == 1 else 5
    budget = TurnBudget.start(20 + reserve, reserve)

    def plan(state):
        nonlocal choice, page
        if state["force_respond"]:
            from app.application.gates.delivery import UNVERIFIED

            choice = MainAgentStep(action="respond", teaching_policy="standard", answer=UNVERIFIED)
            return OrchestratorStep(action="respond", content=choice.action)
        try:
            choice = runner.main_step(
                state, message=content, attachments=keys, previous=previous, locked_skill=locked_skill
            )
        except WorksheetSubmissionUnavailable:
            from app.application.gates.delivery import UNVERIFIED

            if reads is None:
                raise
            reads.reviewed_page = UNVERIFIED
            choice = MainAgentStep(action="respond", teaching_policy="homework", answer=UNVERIFIED)
        video_request = (
            any(call.tool_id in {"web.search", "web_search"} and call.arguments.get("mode") == "video"
                for call in choice.calls)
            if isinstance(choice, ReadBatch)
            else choice.action == "call_read_tool" and choice.search and choice.search.mode == "video"
        )
        if video_request:
            choice = MainAgentStep(action="respond", teaching_policy="standard", answer=WARD_VIDEO_NOTICE)
            return OrchestratorStep(action="respond", content=choice.action)
        if isinstance(choice, ReadBatch):
            if len(choice.calls) == 1 and choice.calls[0].tool_id == "recall_worksheet_review":
                from app.application.services.tutoring.worksheet_delivery import (
                    recall_counts,
                )

                window = (previous or {}).get("window") or []
                if (
                    reads is not None
                    and not keys
                    and not locked_skill
                    and window
                    and window[-1].get("role") == "assistant"
                ):
                    reads.reviewed_page = recall_counts(window[-1].get("worksheet_counts"))
                if not reads or not reads.reviewed_page:
                    raise ValueError("no approved worksheet in previous turn")
                choice = MainAgentStep(
                    action="respond", teaching_policy="homework", answer=reads.reviewed_page
                )
                return OrchestratorStep(action="respond", content=choice.action)
            if len(choice.calls) == 1 and choice.calls[0].tool_id == "check_written_page":
                from app.agent_specs.worksheet_review import MixedPage
                from app.application.gates.delivery import UNVERIFIED

                if reads is not None and len(keys) == len(preloaded_images) == 1 and preloaded_images[0]:
                    page = MixedPage.model_validate(choice.calls[0].arguments)
                choice = MainAgentStep(action="respond", teaching_policy="homework", answer=UNVERIFIED)
                return OrchestratorStep(action="respond", content=choice.action)
            return OrchestratorStep(action="call_tool", calls=choice.calls)
        if (reads is not None and choice.action == "run_skill" and choice.skill == "edu.worksheet_review"
                and len(keys or []) > 1 and choice.finish_reason != "needs_clarification"):
            reads.worksheet = {"status": "pending", "total": len(keys), "pages": []}
            reads.reviewed_page = f"正在逐页核对 {len(keys)} 张作业，已核对的页面会先显示。"
            choice = MainAgentStep(action="respond", teaching_policy="homework", answer=reads.reviewed_page)
            return OrchestratorStep(action="respond", content=choice.action)
        if choice.action == "call_read_tool":
            step = _read_step(choice)
            spec = runner.tools.get_spec(step.tool_id) if step else None
            if (
                choice.teaching_policy == "standard"
                and spec
                and spec.access == "read"
                and step not in calls
                and len(calls) < 2
            ):
                calls.append(step)
                return step
            choice = MainAgentStep(
                action="respond",
                teaching_policy=choice.teaching_policy,
                answer="暂时没有查到更多可靠资料，可以换个角度继续探索。",
            )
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

    outcome = runner.run(
        planner=plan,
        message=content,
        attachments=keys,
        budget=budget,
        max_steps=3,
        max_gate_repairs=0,
        gates={"tutoring.answer_protection": protected_route},
    )
    if outcome.status != "completed" or not choice:
        return MainAgentStep(action="run_skill", skill="edu.homework_tutoring", teaching_policy="homework")
    if page is not None and reads is not None:
        from app.application.gates.delivery import UNVERIFIED
        from app.application.services.tutoring.worksheet_delivery import page_feedback, review_page
        from app.bootstrap.math_engine import math_engine
        from app.infrastructure.ai.client import model_time_budget
        from app.infrastructure.ai.errors import ModelGatewayError
        from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

        from app.application.services.tutoring.worksheet_read import refine_page

        receipt, marks = [], []
        page = refine_page(preloaded_images[0], page, seconds=min(8, budget.remaining()))
        # Work stops before the reserve. Only the independent gate may spend it.
        timed_out = False
        try:
            with model_time_budget(budget.remaining(delivery=True)):
                approved = review_page(
                    page,
                    image=preloaded_images[0],
                    question=content,
                    previous=previous or {},
                    engine=math_engine(),
                    judge=QwenLeakJudge(bounded_review=True),
                    receipt=receipt, marks=marks,
                )
        except TimeoutError:
            approved = None
            timed_out = True
        except (ValueError, OSError, ModelGatewayError):
            approved = None
        if approved and marks:
            reads.worksheet = {"status": "ready", "total": 1, "pages": [page_feedback(page, approved, marks, receipt)]}
        elif timed_out and len(keys or []) == 1:
            reads.worksheet = {"status": "pending", "total": 1, "pages": []}
            reads.reviewed_page = "这页题目较多，正在后台为你分区核对，完成后会自动显示。"
            return choice.model_copy(update={"answer": reads.reviewed_page})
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
                        reads.searcher = runner.ctx.extras.get("web_search")
                        reads.photo_ref = row["photo_ref"]
                        break
        if reads.photo_ref and choice.answer:
            clean = _strip_internal_photo_refs(choice.answer)
            choice = choice.model_copy(update={"answer": clean or None})
    return choice
