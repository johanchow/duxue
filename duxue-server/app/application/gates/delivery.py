"""Independent student text review. Never echo an unapproved candidate."""

from __future__ import annotations

import json

from app.agent_runtime.primitives import GateVerdict
from app.agent_specs.runtime import notify_node_started
from app.application.gates.catalog import STUDENT_TEXT
from app.application.gates.exit_checks import _check_text_leak
from app.application.gates.observation import gate
from app.infrastructure.ai.client import model_time_budget, remaining_model_time
from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

UNVERIFIED = "这次没能完成核对。如果整页题目较多或局部较模糊，请把作业分成上下两半拉近重拍，或直接告诉我你想先看哪一题（如“看第 3 题”）。"


@gate(STUDENT_TEXT)
def review_text(answer: str, question: str, window: list[dict]) -> GateVerdict:
    if not answer.strip():
        return GateVerdict(verdict="deny", reason_code="empty_answer")
    notify_node_started("tutoring.exit_gate")
    context = json.dumps({"student": question, "recent": window}, ensure_ascii=False)
    with model_time_budget(4.0):
        result = _check_text_leak(
            QwenLeakJudge(bounded_review=True),
            answer,
            None,
            context,
            [],
            phase="direct",
        )
        remaining_model_time()
    if isinstance(result, dict):
        if result.get("leaks") is True or result.get("answer_protected") is True:
            return GateVerdict(verdict="deny", reason_code="protected_answer")
        if result.get("leaks") is False and result.get("answer_protected") is False:
            return GateVerdict(verdict="allow", reason_code="approved")
    return GateVerdict(verdict="unknown", reason_code="invalid_result")


def approved_text(answer: str, question: str, window: list[dict]) -> bool:
    try:
        return review_text(answer, question, window).verdict == "allow"
    except Exception:  # noqa: BLE001 - withhold the candidate on any judge failure
        return False
