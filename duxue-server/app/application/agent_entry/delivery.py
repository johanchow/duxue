"""Independent student text review. Never echo an unapproved candidate."""

from __future__ import annotations

import json

from app.agent_specs.runtime import notify_node_started
from app.application.capabilities.tutoring.exit_checks import _check_text_leak
from app.infrastructure.ai.client import model_time_budget, remaining_model_time
from app.infrastructure.ai.tutor_turn_model import QwenLeakJudge

UNVERIFIED = "这次没能完成核对，请稍后再试。"


def approved_text(answer: str, question: str, window: list[dict]) -> bool:
    if not answer.strip():
        return False
    notify_node_started("tutoring.exit_gate")
    context = json.dumps({"student": question, "recent": window}, ensure_ascii=False)
    try:
        with model_time_budget(4.0):
            result = _check_text_leak(
                QwenLeakJudge(bounded_review=True),
                answer,
                None,
                context,
                [],
                phase="direct",
            )
            remaining_model_time()  # discard late replies even if the provider ignored its deadline
    except Exception:  # noqa: BLE001 - any judge failure must withhold the candidate
        return False
    return (
        isinstance(result, dict)
        and result.get("leaks") is False
        and result.get("answer_protected") is False
    )
